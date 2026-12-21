import json
import logging
import threading
import time
from collections import deque
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path
from typing import List, Optional, Tuple

import depthai as dai
import numpy as np
from scipy.spatial.transform import Rotation

from utils import camera_imu
from utils.aprilgrid import Detection, Detector
from utils.charuco import BOARDS, CharucoDetector
from utils.board_config import ImuMounting
from utils.calibration import POSES, Intrinsics, fit_intrinsics, orientation_error
from utils.device_info import CameraSetup, read_device_info

logger = logging.getLogger(__name__)

IMU_RATE_HZ = 200
# 25 Hz to the frontend graph, whatever rate the IMU gives
GRAPH_PERIOD = timedelta(milliseconds=40)
GRAPH_WINDOW = 250  # graph samples kept (10 s)
# Samples right after Capture are ignored, while the hand lets go.
SETTLE = timedelta(seconds=0.5)
MAX_ACCEL_STD = 0.25  # m/s^2; above this the device moved during the capture
MIN_SAMPLES = 50
# Targets the user can pick: the AprilGrid, and the ChArUco boards of DepthAI's calibrate.py.
TARGETS = ["aprilgrid", *BOARDS]
MAX_RECORDING_SECONDS = 180.0
MAX_REPROJECTION_PX = 1.0  # mean; above it the target or the intrinsics do not fit
# Distance to the board design above which the user is warned.
MAX_DESIGN_TRANSLATION_CM = 2.0


@dataclass
class _Recording:
    """Target detections (unit tag size) and RAW IMU samples, in seconds of the device clock."""

    detections: List[Tuple[float, Detection]]
    gyro: List[Tuple[float, ...]]
    accel: List[Tuple[float, ...]]
    start: Optional[float] = None
    end: Optional[float] = None


class ImuCalibrator(dai.node.ThreadedHostNode):
    """Six poses for the accelerometer and gyroscope, then a recording of the AprilGrid for the IMU -> camera
    transform. The frontend drives it through `state()` and `action()`.

    Services call in from the RemoteConnection thread and the solve runs in its own thread, so all state is
    guarded by one lock.
    """

    def __init__(self) -> None:
        super().__init__()
        self.imu_input = self.createInput()
        self.frame_input = self.createInput()
        # Detection may lag; frames keep their timestamps.
        self.frame_input.setBlocking(False)
        self.frame_input.setMaxSize(2)
        self._lock = threading.Lock()
        self._recent: deque = deque(maxlen=IMU_RATE_HZ // 2)
        self._graph: deque = deque(maxlen=GRAPH_WINDOW)
        self._packets = 0
        self._graph_time: Optional[timedelta] = None
        self._corners_seen = 0
        self._target = TARGETS[0]
        # Lets the frontend tell a backend restart from a stale reply.
        self._session = int(time.time())
        self._reset()

    def build(
        self,
        imu_out: dai.Node.Output,
        frames_out: dai.Node.Output,
        device: dai.Device,
        mounting: ImuMounting,
        camera: CameraSetup,
        output_dir: Path,
        capture_seconds: float,
    ) -> "ImuCalibrator":
        imu_out.link(self.imu_input)
        frames_out.link(self.frame_input)
        self._device = device
        self._mounting = mounting
        self._camera = camera
        self._detector = self._detector_for(self._target)
        self._output_dir = output_dir
        self._capture_duration = timedelta(seconds=capture_seconds)
        self._device_info = read_device_info(device, mounting, camera.socket)
        return self

    def _reset(self) -> None:
        self._accel_means: List[np.ndarray] = []
        self._gyro_means: List[np.ndarray] = []
        self._samples: List[Tuple[float, ...]] = []
        self._capture_start: Optional[timedelta] = (
            None  # dai.Clock time, set while capturing
        )
        self._intrinsics: Optional[Intrinsics] = None
        self._reset_motion()

    def _reset_motion(self) -> None:
        self._recording: Optional[_Recording] = None
        self._solving = False
        self._solve_progress = 0.0
        self._motion: Optional[camera_imu.Result] = None
        self._tag_cm: Optional[float] = None
        self._result: Optional[dict] = None
        self._flashed = False
        self._message = ""

    def run(self) -> None:
        while self.isRunning():
            frame = self.frame_input.tryGet()
            if frame is not None:
                self._ingest_frame(frame)
            imu_data = self.imu_input.tryGetAll()
            with self._lock:
                for data in imu_data:
                    for packet in data.packets:
                        self._ingest(packet)
            if frame is None and not imu_data:
                time.sleep(0.002)

    def _ingest_frame(self, frame: dai.ImgFrame) -> None:
        if self._step() != "motion" or self._solving:
            return
        # Outside the lock: it takes a few ms.
        detector = self._detector
        detection = detector.detect(frame.getFrame())
        stamp = frame.getTimestampDevice(
            dai.CameraExposureOffset.MIDDLE
        ).total_seconds()
        with self._lock:
            if detector is not self._detector:  # the target changed meanwhile
                return
            self._corners_seen = 0 if detection is None else len(detection.points)
            recording = self._recording
            if recording and recording.end is None and detection is not None:
                recording.detections.append((stamp, detection))

    def _ingest(self, packet: dai.IMUPacket) -> None:
        a, g = packet.acceleroMeter, packet.gyroscope
        self._recent.append((a.x, a.y, a.z))
        # Packet time, not arrival time: a lagging link must not shorten the capture.
        start, now = self._capture_start, a.getTimestamp()
        if start is not None and now >= start:
            self._samples.append((a.x, a.y, a.z, g.x, g.y, g.z))
            if now >= start + self._capture_duration:
                self._finish_capture()
        recording = self._recording
        if recording and recording.end is None:
            accel_time = a.getTimestampDevice().total_seconds()
            if recording.start is None:
                recording.start = accel_time
            recording.accel.append((accel_time, a.x, a.y, a.z))
            recording.gyro.append(
                (g.getTimestampDevice().total_seconds(), g.x, g.y, g.z)
            )
            if accel_time - recording.start > MAX_RECORDING_SECONDS:
                recording.end = accel_time
                self._start_solve()
        self._packets += 1
        if self._graph_time is None or now - self._graph_time >= GRAPH_PERIOD:
            self._graph_time = now
            self._graph.append(
                {"seq": self._packets, "accel": _vec(a), "gyro": _vec(g)}
            )

    def _imu_ready(self) -> bool:
        # The IMU can take a few seconds to start streaming after pipeline start (seen on RVC4).
        return len(self._recent) == self._recent.maxlen

    def _step(self) -> str:
        if self._result is not None:
            return "results"
        return (
            "poses"
            if self._intrinsics is None or self._intrinsics.problems
            else "motion"
        )

    def state(self, since: int) -> dict:
        with self._lock:
            step = self._step()
            recent = np.asarray(self._recent) if self._imu_ready() else None
            index = min(len(self._accel_means), len(POSES) - 1)
            orientation = None
            if (
                recent is not None
                and step == "poses"
                and self._accel_means
                and not self._intrinsics
            ):
                orientation = orientation_error(recent.mean(axis=0), self._accel_means)
            recording = self._recording
            return {
                "session": self._session,
                "seq": self._packets,
                "step": step,
                "imuReady": recent is not None,
                "still": recent is not None and _is_still(recent),
                "message": self._message,
                "pose": {
                    "index": index + 1,
                    "count": len(POSES),
                    "instruction": POSES[index].instruction,
                    "capturing": self._capture_start is not None,
                    "progress": self._progress(),
                    "orientationError": orientation,
                    "problems": self._intrinsics.problems if self._intrinsics else [],
                },
                "motion": {
                    "socket": self._camera.socket.name,
                    "target": self._target,
                    "targets": TARGETS,
                    "cornersSeen": self._corners_seen,
                    "recording": bool(recording and recording.end is None),
                    "recorded": bool(recording and recording.end is not None),
                    "seconds": _duration(recording),
                    "images": len(recording.detections) if recording else 0,
                    "solving": self._solving,
                    "solveProgress": self._solve_progress,
                    "tagCm": self._tag_cm,
                },
                "samples": [s for s in self._graph if s["seq"] > since],
                "device": self._device_info,
                "result": self._result and {**self._result, "flashed": self._flashed},
            }

    def _detector_for(self, target: str) -> Detector:
        camera = self._camera
        if target in BOARDS:
            return CharucoDetector(
                camera.matrix, camera.distortion, camera.fisheye, target
            )
        return Detector(camera.matrix, camera.distortion, camera.fisheye)

    def action(
        self, name: str, tag_cm: Optional[float] = None, target: str = ""
    ) -> dict:
        with self._lock:
            step = self._step()
            recording = self._recording
            busy = self._solving or (recording is not None and recording.end is None)
            if (
                name == "capture"
                and step == "poses"
                and self._capture_start is None
                and self._imu_ready()
            ):
                if self._intrinsics:  # the six poses gave a bad fit: start them again
                    self._reset()
                self._samples = []
                self._message = ""
                self._capture_start = dai.Clock.now() + SETTLE
            elif (
                name == "back"
                and step == "poses"
                and self._capture_start is None
                and self._accel_means
            ):
                self._intrinsics = None
                self._accel_means.pop()
                self._gyro_means.pop()
                self._message = ""
            elif (
                name == "target"
                and step == "motion"
                and recording is None
                and target in TARGETS
            ):
                # Only before recording: a recording's detections belong to its target.
                self._target, self._corners_seen = target, 0
                self._detector = self._detector_for(target)
            elif name == "start" and step == "motion" and not busy and tag_cm:
                self._message = ""
                self._tag_cm = float(tag_cm)
                self._recording = _Recording([], [], [])
            elif name == "stop" and recording is not None and recording.end is None:
                recording.end = recording.accel[-1][0] if recording.accel else 0.0
                self._start_solve()
            elif (
                name == "calibrate"
                and step in ("motion", "results")
                and not busy
                and recording
                and tag_cm
            ):
                self._tag_cm = float(tag_cm)  # again, with another tag size
                self._result = None
                self._flashed = False
                self._start_solve()
            elif name == "record" and step in ("motion", "results") and not busy:
                self._reset_motion()
            elif name == "redo" and not busy:
                self._reset()
            elif (
                name == "flash"
                and step == "results"
                and not self._result["problems"]
                and not self._flashed
            ):
                self._flash()
            else:
                return {"ok": False}
            return {"ok": True}

    def _progress(self) -> float:
        if self._capture_start is None:
            return 0.0
        elapsed = max(timedelta(0), dai.Clock.now() - self._capture_start)
        return min(1.0, elapsed / self._capture_duration)

    def _finish_capture(self) -> None:
        self._capture_start = None
        samples = np.asarray(self._samples)
        if len(samples) < MIN_SAMPLES:
            self._message = f"Only {len(samples)} IMU samples received. Capture again."
            return
        accel_mean = samples[:, :3].mean(axis=0)
        if not _is_still(samples[:, :3]):
            self._message = (
                "The device moved during the capture. Hold it still and capture again."
            )
            return
        if orientation_error(accel_mean, self._accel_means):
            self._message = "Capture rejected: wrong orientation. Match the photo and capture again."
            return
        self._accel_means.append(accel_mean)
        self._gyro_means.append(samples[:, 3:].mean(axis=0))
        if len(self._accel_means) == len(POSES):
            self._intrinsics = fit_intrinsics(
                np.asarray(self._accel_means), np.asarray(self._gyro_means)
            )

    def _start_solve(self) -> None:
        self._solving, self._solve_progress = True, 0.0
        threading.Thread(
            target=self._solve, args=(self._recording, self._tag_cm / 100), daemon=True
        ).start()

    def _solve(self, recording: _Recording, tag_size: float) -> None:
        def progress(iteration: int, iterations: int) -> bool:
            self._solve_progress = iteration / iterations
            return self.isRunning()

        try:
            gyro, accel = np.asarray(recording.gyro), np.asarray(recording.accel)
            if not len(gyro):
                raise camera_imu.CalibrationError(
                    "The IMU sent no data during the recording."
                )
            detections = [(t, d.scaled(tag_size)) for t, d in recording.detections]
            motion = camera_imu.calibrate(
                detections,
                (self._camera.matrix[0, 0], self._camera.matrix[1, 1]),
                gyro[:, 0],
                gyro[:, 1:],
                accel[:, 0],
                self._intrinsics.accelerometer(accel[:, 1:]),
                progress,
            )
        except (camera_imu.CalibrationError, np.linalg.LinAlgError) as e:
            with self._lock:
                self._solving = False
                self._message = str(e)
            return
        with self._lock:
            self._solving = False
            self._motion = motion
            self._result = self._result_dict()
            report = {
                "mountingSource": self._mounting.source,
                "poseAccelerometerMeans": np.asarray(self._accel_means).tolist(),
                "poseGyroscopeMeans": np.asarray(self._gyro_means).tolist(),
                **self._result,
            }
        try:  # outside the lock: writing the recording takes a while
            self._save_report(report, recording)
        except OSError as e:
            with self._lock:
                self._message = f"Report not saved: {e}"

    def _result_dict(self) -> dict:
        motion, intrinsics = self._motion, self._intrinsics
        # The board design holds for the camera it names only.
        spec = (
            self._mounting.spec_rotation
            if self._camera.socket == self._mounting.socket
            else None
        )
        accelerometer, gyroscope = intrinsics.stored(motion.rotation)
        problems = []
        if motion.reprojection_px > MAX_REPROJECTION_PX:
            problems.append(
                f"The target corners are {motion.reprojection_px:.2f} px off on average. "
                "Check the tag or square size and record again with smoother motion."
            )
        translation_cm = 100 * motion.translation
        design_cm = np.asarray(self._mounting.spec_translation_cm, dtype=float)
        warnings = []
        design_angle = None
        if spec is not None:
            design_angle = float(
                np.degrees(Rotation.from_matrix(motion.rotation @ spec.T).magnitude())
            )
        if design_angle is not None and design_angle > 5:
            warnings.append(
                f"The rotation is {design_angle:.0f} deg from the board design. "
                "This is expected for a camera mounted at an angle to the IMU."
            )
        if (
            spec is not None
            and np.linalg.norm(translation_cm - design_cm) > MAX_DESIGN_TRANSLATION_CM
        ):
            warnings.append(
                "The IMU position differs from the board design by more than 2 cm."
            )
        return {
            "socket": self._camera.socket.name,
            "rotation": motion.rotation.tolist(),
            "translationCm": translation_cm.tolist(),
            "designTranslationCm": design_cm.tolist() if spec is not None else None,
            "designAngleDeg": design_angle,
            "timeShiftMs": 1e3 * motion.time_shift,
            "reprojectionPx": motion.reprojection_px,
            "gyroErrorRadS": motion.gyro_error,
            "accelErrorMS2": motion.accel_error,
            "images": motion.images,
            "accelerometer": accelerometer.tolist(),
            "gyroscope": gyroscope.tolist(),
            "accelFitError": intrinsics.fit_error,
            "target": self._target,
            "tagCm": self._tag_cm,
            "problems": problems,
            "warnings": warnings,
        }

    def _save_report(self, report: dict, recording: _Recording) -> None:
        self._output_dir.mkdir(parents=True, exist_ok=True)
        stamp = f"{datetime.now():%Y%m%d_%H%M%S}"
        path = self._output_dir / f"imu_calibration_{stamp}.json"
        path.write_text(json.dumps(report, indent=2))
        # The recording itself, to solve it again offline (points in tags or squares:
        # scale by tagCm / 100).
        np.savez_compressed(
            self._output_dir / f"imu_recording_{stamp}.npz",
            gyro=np.asarray(recording.gyro),
            accel=np.asarray(recording.accel),
            image_times=np.array([t for t, _ in recording.detections]),
            corner_counts=np.array([len(d.points) for _, d in recording.detections]),
            points=np.concatenate([d.points for _, d in recording.detections]),
            normalized=np.concatenate([d.normalized for _, d in recording.detections]),
            poses=np.array([d.target_to_camera for _, d in recording.detections]),
            camera_matrix=self._camera.matrix,
            scale=self._intrinsics.scale,
            offset=self._intrinsics.offset,
        )
        logger.info("Saved calibration report to %s", path)

    def _flash(self) -> None:
        motion, mounting = self._motion, self._mounting
        accelerometer, gyroscope = self._intrinsics.stored(motion.rotation)
        translation = 100 * motion.translation
        # The board design holds for the camera it names only.
        design = (
            mounting.spec_translation_cm
            if self._camera.socket == mounting.socket
            else translation
        )
        try:
            calibration = self._device.readCalibration2()
            self._output_dir.mkdir(parents=True, exist_ok=True)
            backup = (
                self._output_dir
                / f"calibration_backup_{datetime.now():%Y%m%d_%H%M%S}.json"
            ).resolve()
            # Not eepromToJsonFile: it returns True even when the write failed.
            backup.write_text(json.dumps(calibration.eepromToJson(), indent=2))
            calibration.setAccelerometerCalibration(accelerometer.tolist())
            calibration.setGyroscopeCalibration(gyroscope.tolist())
            calibration.setImuExtrinsics(
                self._camera.socket,
                motion.rotation.tolist(),
                translation.tolist(),
                list(design),
            )
            self._device.flashCalibration(calibration)
        except (OSError, RuntimeError) as e:
            self._message = f"Flash failed: {e}"
            return
        self._flashed = True
        self._message = f"Flashed. Previous calibration saved to {backup}"
        # The flashed values become the "old" calibration the frontend compares against.
        self._device_info = read_device_info(
            self._device, mounting, self._camera.socket
        )
        logger.info(self._message)


def _duration(recording: Optional[_Recording]) -> float:
    if not recording or recording.start is None or not recording.accel:
        return 0.0
    return recording.accel[-1][0] - recording.start


def _vec(v) -> List[float]:
    return [round(v.x, 4), round(v.y, 4), round(v.z, 4)]


def _is_still(accel: np.ndarray) -> bool:
    return bool(np.linalg.norm(accel.std(axis=0)) <= MAX_ACCEL_STD)
