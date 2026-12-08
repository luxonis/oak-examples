"""Host node that feeds the camera pair and the IMU to okvis_live and turns its output into Visualizer messages."""

import logging
import threading
import time
from datetime import timedelta
from pathlib import Path

import depthai as dai
import numpy as np

from utils.okvis_process import OkvisProcess

logger = logging.getLogger(__name__)

QUALITY = ("good", "marginal", "LOST")
# OKVIS world (z up, gravity aligned) -> Visualizer point-cloud frame (x right, y down, z forward), in mm.
WORLD_TO_VIEW = np.array([[1.0, 0.0, 0.0], [0.0, 0.0, -1.0], [0.0, 1.0, 0.0]]) * 1000.0
MAX_LANDMARKS = 100_000
CLOUD_PERIOD_S = 0.5
# An estimate counts as diverged (treated like LOST) when it moves faster than this between two poses or ends
# up this far from where tracking started. OKVIS that lost tracking can drift to 10^6 m within minutes.
DIVERGED_SPEED_M_S = 20.0
DIVERGED_DISTANCE_M = 10_000.0


def gray(frame: dai.ImgFrame) -> np.ndarray:
    """The luma plane of a GRAY8 / RAW8 / NV12 frame as a (height, width) uint8 array."""
    h, w, stride = frame.getHeight(), frame.getWidth(), frame.getStride()
    data = np.asarray(frame.getData())
    return data[: h * stride].reshape(h, stride)[:, :w]


def cloud(
    points_w: np.ndarray, colors: np.ndarray, reference: dai.Buffer
) -> dai.PointCloudData:
    message = dai.PointCloudData()
    pts = (
        (points_w @ WORLD_TO_VIEW.T).astype(np.float32)
        if len(points_w)
        else np.zeros((0, 3), np.float32)
    )
    message.setPointsRGB(pts, colors.astype(np.uint8))
    message.setTimestamp(reference.getTimestamp())
    message.setTimestampDevice(reference.getTimestampDevice())
    message.setSequenceNum(reference.getSequenceNum())
    return message


class OkvisSlam(dai.node.ThreadedHostNode):
    """Inputs: frames (MessageGroup with the configured camera names), imu (IMUData).
    Outputs: image (first camera), annotations (status text), trajectory and landmarks (PointCloudData).
    """

    def __init__(self):
        super().__init__()
        self.frames = self.createInput("frames", blocking=False, queueSize=2)
        self.imu = self.createInput("imu", blocking=False, queueSize=50)
        self.image = self.createOutput("image")
        self.annotations = self.createOutput("annotations")
        self.trajectory = self.createOutput("trajectory")
        self.landmarks = self.createOutput("landmarks")
        self._lock = threading.Lock()
        self._poses = {}  # state id -> position in the OKVIS world [m]
        self._landmarks = {}  # landmark id -> position in the OKVIS world [m]
        self._quality = None
        self._counters = (0, 0)  # frames received / accepted by okvis_live
        self._ready = threading.Event()
        self.okvis = None
        self._generation = (
            0  # okvis_live process number; records of an older one are ignored
        )
        self._last_pose = None  # (t_ns, position) of the newest estimate
        self._lost_since = (
            None  # monotonic time since when tracking is LOST or diverged
        )
        self._resets = 0
        self._reset_at = (
            None  # monotonic time of the last reset, until the first estimate after it
        )

    def build(
        self,
        frames: dai.Node.Output,
        imu: dai.Node.Output | None,
        names,
        bundle_dir: Path,
        config_path: Path,
        imu_enabled: bool,
        reset_after_lost: float = 3.0,
    ):
        frames.link(self.frames)
        if imu is not None:
            imu.link(self.imu)
        self.names = list(names)
        self.bundle_dir = bundle_dir
        self.config_path = config_path
        self.imu_enabled = imu_enabled
        self.reset_after_lost = reset_after_lost
        return self

    def _start_okvis(self):
        self._generation += 1
        generation = self._generation
        self.okvis = OkvisProcess(
            self.bundle_dir,
            self.config_path,
            lambda kind, data: self._on_record(kind, data, generation),
        )
        logger.info("okvis_live started (pid %d)", self.okvis.pid)

    def _diverged(self, data):
        if self._last_pose is None:
            return False
        t0, p0 = self._last_pose
        dt = (data["t_ns"] - t0) * 1e-9
        speed = np.linalg.norm(data["p"] - p0) / dt if dt > 0 else 0.0
        return (
            speed > DIVERGED_SPEED_M_S
            or np.linalg.norm(data["p"]) > DIVERGED_DISTANCE_M
        )

    def _on_record(self, kind, data, generation):
        with self._lock:
            if generation != self._generation:
                return
            if kind == "S":
                self._counters = data
                self._ready.set()
            elif kind == "P":
                lost = data["quality"] >= 2 or self._diverged(data)
                self._last_pose = (data["t_ns"], data["p"])
                if lost and self._lost_since is None:
                    self._lost_since = time.monotonic()
                elif not lost:
                    self._lost_since = None
                if self._reset_at is not None:
                    logger.info(
                        "okvis_live re-initialised %.1f s after reset %d",
                        time.monotonic() - self._reset_at,
                        self._resets,
                    )
                    self._reset_at = None
                self._poses[data["id"]] = data["p"]
                self._quality = data["quality"]
            elif kind == "U":
                for i, p in zip(data["id"].tolist(), data["p"]):
                    if i in self._poses:
                        self._poses[i] = p
            elif kind == "L":
                for i, p in zip(data["id"].tolist(), data["p"]):
                    self._landmarks[i] = p
                excess = len(self._landmarks) - MAX_LANDMARKS
                if excess > 0:
                    for k in list(self._landmarks)[:excess]:
                        del self._landmarks[k]

    def _status(self, reference, rates):
        with self._lock:
            quality, n_poses, n_landmarks = (
                self._quality,
                len(self._poses),
                len(self._landmarks),
            )
            position = self._poses[max(self._poses)] if self._poses else None
        if self._reset_at is not None:
            state = f"OKVIS2-X: reset {self._resets} after tracking was lost, reinitialising"
        elif not self._ready.is_set():
            state = "OKVIS2-X: loading"
        elif quality is None:
            state = "OKVIS2-X: initialising (waiting for the first estimate)"
        else:
            state = f"OKVIS2-X: tracking {QUALITY[min(quality, 2)]}"
        lines = [
            state,
            f"camera {rates[0]:.1f} sets/s, SLAM {rates[1]:.1f} frames/s, IMU {'on' if self.imu_enabled else 'off'}",
            f"{n_poses} states, {n_landmarks} landmarks"
            + (f", {self._resets} resets" if self._resets else ""),
        ]
        if position is not None:
            lines.append("position [m]: x %.2f  y %.2f  z %.2f" % tuple(position))
        annotations = dai.ImgAnnotations()
        annotation = dai.ImgAnnotation()
        for i, line in enumerate(lines):
            text = dai.TextAnnotation()
            text.position = dai.Point2f(0.01, 0.05 + 0.06 * i, True)
            text.text = line
            text.fontSize = 18
            text.textColor = (
                dai.Color(1.0, 1.0, 1.0, 1.0)
                if i
                else (
                    dai.Color(0.2, 1.0, 0.2, 1.0)
                    if quality == 0
                    else dai.Color(1.0, 0.8, 0.2, 1.0)
                )
            )
            text.backgroundColor = dai.Color(0.0, 0.0, 0.0, 0.6)
            annotation.texts.append(text)
        annotations.annotations.append(annotation)
        annotations.setTimestamp(reference.getTimestamp())
        annotations.setTimestampDevice(reference.getTimestampDevice())
        annotations.setSequenceNum(reference.getSequenceNum())
        return annotations, lines

    def _clouds(self, reference):
        with self._lock:
            trajectory = np.array(
                [self._poses[k] for k in sorted(self._poses)], dtype=np.float64
            ).reshape(-1, 3)
            landmarks = np.array(
                list(self._landmarks.values()), dtype=np.float64
            ).reshape(-1, 3)
        t_colors = np.tile(
            np.array([[255, 140, 0, 255]], np.uint8), (len(trajectory), 1)
        )
        if len(t_colors):
            t_colors[-1] = (255, 0, 0, 255)  # current position
        if len(landmarks):  # colour landmarks by height (blue low, yellow high)
            z = landmarks[:, 2]
            s = np.clip(
                (z - np.percentile(z, 5))
                / max(np.ptp(np.percentile(z, [5, 95])), 1e-6),
                0,
                1,
            )
            l_colors = np.stack(
                [255 * s, 255 * s, 255 * (1 - s), np.full_like(s, 255)], axis=1
            )
        else:
            l_colors = np.zeros((0, 4))
        return cloud(trajectory, t_colors, reference), cloud(
            landmarks, l_colors, reference
        )

    def _okvis_rss_mib(self):
        try:
            with open(f"/proc/{self.okvis.pid}/status") as f:
                for line in f:
                    if line.startswith("VmRSS:"):
                        return int(line.split()[1]) / 1024
        except OSError:
            pass
        return float("nan")

    def _reset_okvis(self, lost_for):
        """Restart okvis_live with fresh state. OKVIS2-X keeps every keyframe for good, and once tracking is
        lost it makes one almost every frame, so this also returns all of its memory."""
        rss = self._okvis_rss_mib()
        self.okvis.close()
        with self._lock:
            self._resets += 1
            logger.warning(
                "Tracking lost or diverged for %.1f s: reset %d, restarting okvis_live (its RSS was %.0f MiB)",
                lost_for,
                self._resets,
                rss,
            )
            # The new OKVIS world starts again at the origin, unrelated to the old one: start a new map.
            self._poses.clear()
            self._landmarks.clear()
            self._quality = None
            self._counters = (0, 0)
            self._last_pose = None
            self._lost_since = None
            self._reset_at = time.monotonic()
            self._ready.clear()
        self._start_okvis()

    def run(self):
        self._start_okvis()
        sent = 0
        last_stats_t, last_stats = time.monotonic(), (0, 0, 0)
        last_cloud = 0.0
        rates = (0.0, 0.0)
        annotations = None
        try:
            while self.isRunning() and self.okvis.running():
                busy = False
                for imu_data in self.imu.tryGetAll() if self.imu_enabled else []:
                    busy = True
                    if self._ready.is_set():
                        self.okvis.send_imu(
                            (
                                int(
                                    p.gyroscope.getTimestamp()
                                    / timedelta(microseconds=1)
                                )
                                * 1000,
                                (p.gyroscope.x, p.gyroscope.y, p.gyroscope.z),
                                (
                                    p.acceleroMeter.x,
                                    p.acceleroMeter.y,
                                    p.acceleroMeter.z,
                                ),
                            )
                            for p in imu_data.packets
                        )
                group = self.frames.tryGet()
                if group is not None:
                    busy = True
                    frames = [group[name] for name in self.names]
                    first = frames[0]
                    if self._ready.is_set():
                        t_ns = (
                            int(first.getTimestamp() / timedelta(microseconds=1)) * 1000
                        )
                        self.okvis.send_frames(t_ns, [gray(f) for f in frames])
                        sent += 1
                    self.image.send(first)
                    now = time.monotonic()
                    if now - last_stats_t >= 2.0:
                        received, accepted = self._counters
                        dt = now - last_stats_t
                        rates = (
                            (sent - last_stats[0]) / dt,
                            (accepted - last_stats[2]) / dt,
                        )
                        last_stats_t, last_stats = now, (sent, received, accepted)
                        annotations, lines = self._status(first, rates)
                        logger.info(" | ".join(lines))
                    if annotations is None or now - last_cloud >= CLOUD_PERIOD_S:
                        annotations, _ = self._status(first, rates)
                    annotations.setTimestamp(first.getTimestamp())
                    annotations.setSequenceNum(first.getSequenceNum())
                    self.annotations.send(annotations)
                    if now - last_cloud >= CLOUD_PERIOD_S:
                        last_cloud = now
                        trajectory, landmarks = self._clouds(first)
                        self.trajectory.send(trajectory)
                        self.landmarks.send(landmarks)
                lost_since = self._lost_since
                if (
                    self.reset_after_lost > 0
                    and lost_since is not None
                    and time.monotonic() - lost_since >= self.reset_after_lost
                ):
                    self._reset_okvis(time.monotonic() - lost_since)
                    sent, last_stats = 0, (0, 0, 0)
                if not busy:
                    time.sleep(0.002)
            if not self.okvis.running():
                logger.error(
                    "okvis_live exited with code %s", self.okvis.proc.returncode
                )
                self.stopPipeline()
        finally:
            self.okvis.close()
