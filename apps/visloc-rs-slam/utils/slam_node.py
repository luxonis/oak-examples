"""Host node that runs visloc-rs on a stereo pair plus IMU and publishes Visualizer messages."""

import itertools
import logging
import queue
import threading
import time
from datetime import timedelta
from pathlib import Path

import depthai as dai
import numpy as np

from .visloc_backend import (
    NativeEstimator,
    StereoCalibration,
    StereoImuSynchronizer,
    pose_matrix,
    to_ns,
    tracking_valid,
)

logger = logging.getLogger(__name__)

VIO_COLOR = (150, 150, 150, 255)
MAP_PATH_COLOR = (80, 220, 100, 255)
CURRENT_COLOR = (255, 80, 60, 255)
LANDMARK_COLOR = (120, 175, 230, 255)
MAX_TRAJECTORY_POINTS = 5000


class VislocSlam(dai.node.ThreadedHostNode):
    """Pairs CAM_B/CAM_C frames with IMU samples and runs the native estimator.

    Modes: SLAM with a temporary map (default), SLAM that saves its map
    (``save_map``), or localization against a saved map (``localize_map``).

    Outputs:
    - ``image``: undistorted left image the estimator tracks on (grey, sent as NV12).
    - ``annotations``: tracked features and a status line for ``image``.
    - ``map``: the raw VIO path (grey), the map-frame path (green, red =
      current) and landmarks (blue): the live map's in SLAM, the saved map's
      in localization. Positions of the left camera, in millimetres, in the
      gravity-aligned map frame (z up).
    """

    def __init__(self):
        super().__init__()
        self.left = self.createInput("left")
        self.right = self.createInput("right")
        self.imu = self.createInput("imu")
        for source, size in ((self.left, 8), (self.right, 8), (self.imu, 200)):
            source.setMaxSize(size)
            source.setBlocking(True)
        self.image = self.createOutput("image")
        self.annotations = self.createOutput("annotations")
        self.map = self.createOutput("map")

    def build(
        self,
        left,
        right,
        imu,
        calibration,
        binary,
        config,
        work_dir,
        frontend="stereo",
        max_map_mb=2048,
        save_map=None,
        localize_map=None,
    ):
        left.link(self.left)
        right.link(self.right)
        imu.link(self.imu)
        self.calibration = StereoCalibration(
            calibration, (dai.CameraBoardSocket.CAM_B, dai.CameraBoardSocket.CAM_C)
        )
        logger.info(
            f"Stereo baseline from device calibration: {self.calibration.baseline * 100:.1f} cm"
        )
        self.binary, self.config, self.work_dir, self.frontend = (
            binary,
            config,
            Path(work_dir),
            frontend,
        )
        self.save_map, self.localize_map = save_map, localize_map
        self.max_map_bytes = max_map_mb * 1024 * 1024
        self._chroma = None
        self.save_requests = queue.Queue()
        self.request_ids = itertools.count(1)
        self.state_lock = threading.Lock()
        self.live = {"status": "Starting", "tracking": False}
        self.last_save = None
        self.failure = None
        self.vio_path = []
        self.map_path = []
        self.landmarks = np.empty((0, 3))
        self.status = "Waiting for IMU and stereo frames"
        return self

    def request_save(self, name, directory):
        """Queue a save of the current map to ``directory``; returns the request id.

        The outcome shows up in ``state()["save"]`` once the mapper has written
        the map or refused to.
        """
        if self.localize_map is not None:
            raise ValueError("Maps are saved in mapping mode; this run only localizes.")
        request_id = next(self.request_ids)
        with self.state_lock:
            self.last_save = {"id": request_id, "name": name, "pending": True}
        self.save_requests.put((request_id, name, Path(directory)))
        return request_id

    def state(self):
        """What the frontend shows: live tracking state and the last save."""
        with self.state_lock:
            return {
                **self.live,
                "save": dict(self.last_save) if self.last_save else None,
                "failure": self.failure,
            }

    def _send_saves(self, estimator, pending):
        while True:
            try:
                request_id, name, directory = self.save_requests.get_nowait()
            except queue.Empty:
                return
            logger.info(f"Saving the map as {name!r} to {directory}.")
            estimator.save(directory, request_id)
            pending[request_id] = (name, time.monotonic())

    def _check_saves(self, result, pending):
        outcome = result.get("mapper", {}).get("save")
        if not outcome or outcome.get("id") not in pending:
            return
        name, started = pending.pop(outcome["id"])
        seconds = time.monotonic() - started
        if outcome.get("ok"):
            logger.info(
                f"Map {name!r} saved in {seconds:.1f} s: {outcome['images']} keyframe "
                f"images, {outcome['landmarks']} landmarks."
            )
        else:
            logger.warning(f"Map {name!r} not saved: {outcome.get('error')}")
        with self.state_lock:
            self.last_save = {
                "id": outcome["id"],
                "name": name,
                "pending": False,
                "ok": bool(outcome.get("ok")),
                "error": outcome.get("error"),
                "images": outcome.get("images"),
                "landmarks": outcome.get("landmarks"),
                "seconds": round(seconds, 2),
            }

    def _update_live(self, result, tracking):
        mapper = result.get("mapper", {})
        loc = result.get("localization", {})
        outcomes = loc.get("outcomes", {})
        with self.state_lock:
            self.live = {
                "status": self.status,
                "tracking": tracking,
                "keyframes": mapper.get("keyframes"),
                "landmarks": mapper.get("landmark_count", len(self.landmarks))
                if self.localize_map is None
                else len(self.landmarks),
                "loop_pairs": mapper.get("loop_pairs"),
                "fixes": sum(
                    outcomes.get(k, 0)
                    for k in ("initialized", "accepted", "weak-accepted")
                )
                if loc
                else None,
                "attempts": loc.get("attempts") if loc else None,
                "seconds_since_fix": loc.get("seconds_since_fix") if loc else None,
            }

    def run(self):
        # An exception leaving a host node thread aborts the whole process, so
        # record why SLAM stopped and stop the pipeline instead; main.py reads
        # state()["failure"] once the pipeline has stopped.
        try:
            self._run()
        except Exception as error:
            with self.state_lock:
                self.failure = self.failure or str(error)
            if self.isRunning():
                logger.exception("SLAM stopped")
                self.stopPipeline()

    def _run(self):
        estimator = NativeEstimator(
            self.binary,
            self.config,
            self.calibration,
            self.frontend,
            self.work_dir,
            save_map=self.save_map,
            localize_map=self.localize_map,
        )
        logger.info(f"visloc-rs estimator started; native log: {estimator.log_path}")
        saved_before = self._saved_map_time()
        if self.save_map:
            logger.info(f"The map is saved to {self.save_map} when the app stops.")
        sync = StereoImuSynchronizer()
        last_report = time.monotonic()
        frames = poses = 0
        was_tracking = False
        last_outcome = None
        pending_saves = {}
        try:
            while self.isRunning():
                self._send_saves(estimator, pending_saves)
                active = self._drain(sync)
                while (paired := sync.next()) is not None:
                    header, raw = paired
                    images = [
                        self.calibration.undistort(image, i)
                        for i, image in enumerate(raw)
                    ]
                    result = estimator.process_frame(header, images)
                    frames += 1
                    tracking = tracking_valid(result)
                    if tracking:
                        poses += 1
                        self._add_pose(result)
                    if "map_landmarks" in result:
                        loaded = result["map_landmarks"]
                        logger.info(
                            f"Loaded map {self.localize_map}: {loaded['images']} keyframe "
                            f"images, {loaded['landmarks']} landmarks."
                        )
                        self._set_landmarks(loaded["points"])
                    if "landmarks" in result.get("mapper", {}):
                        self._set_landmarks(result["mapper"]["landmarks"])
                    if tracking != was_tracking:
                        logger.info(
                            "Tracking."
                            if tracking
                            else "Not tracking: estimator not initialized or too few features."
                        )
                        was_tracking = tracking
                    attempt = result.get("localization", {}).get("last_attempt") or {}
                    if attempt and attempt.get("timestamp_ns") != last_outcome:
                        last_outcome = attempt.get("timestamp_ns")
                        if attempt.get("outcome") not in ("not localized", None):
                            logger.info(
                                f"Map fix {attempt['outcome']}: {attempt['inliers']} inliers, "
                                f"{attempt['matching']} search, {attempt['latency_ms']:.0f} ms."
                            )
                    self.status = self._status(result, tracking)
                    self._check_saves(result, pending_saves)
                    self._update_live(result, tracking)
                    self._publish(header["timestamp_ns"], images[0], result)
                    now = time.monotonic()
                    if now - last_report >= 10:
                        map_bytes = estimator.map_bytes(result)
                        vx, vy, vz = result.get("position", (0.0, 0.0, 0.0))
                        logger.info(
                            f"{frames / (now - last_report):.1f} frames/s processed, "
                            f"{poses} tracked poses, {len(self.landmarks)} landmarks, "
                            f"VIO {result.get('vio_ms', 0):.1f} ms, unpaired frames {sync.skipped}, "
                            f"{self._size_label()} {map_bytes / 1e6:.0f} MB, "
                            f"VIO IMU x={vx:+.2f} y={vy:+.2f} z={vz:+.2f} m. {self.status}"
                        )
                        frames, last_report = 0, now
                        if self.localize_map is None and map_bytes > self.max_map_bytes:
                            raise RuntimeError(
                                f"The estimator holding the map reached {map_bytes / 2**20:.0f} MiB; "
                                "save the map and start a new one, or raise --max-map-mb."
                            )
                if not active:
                    time.sleep(0.001)
        except Exception as error:
            if not self.isRunning():
                return  # Output queues close while the pipeline stops.
            # The estimator says why it stopped in its log, e.g. a map made
            # with another camera calibration.
            reason = (
                estimator.last_error() if estimator.process.poll() is not None else None
            )
            with self.state_lock:
                self.failure = reason or str(error)
            raise
        finally:
            estimator.close()
            if self.save_map:
                if self._saved_map_time() != saved_before:
                    logger.info(f"Map saved to {self.save_map}.")
                else:
                    logger.warning(
                        f"No map was saved to {self.save_map}: the mapper had no landmarks "
                        f"yet or saving failed; see {estimator.log_path}."
                    )

    def _saved_map_time(self):
        marker = Path(self.save_map or "") / "map.json"
        return marker.stat().st_mtime_ns if self.save_map and marker.is_file() else None

    def _size_label(self):
        return "estimator memory"

    def _drain(self, sync):
        active = False
        for _ in range(200):
            message = self.imu.tryGet()
            if message is None:
                break
            active = True
            for packet in message.packets:
                acc, gyro = packet.acceleroMeter, packet.gyroscope
                sync.imu(to_ns(acc.getTimestamp()), [acc.x, acc.y, acc.z])
                sync.imu(to_ns(gyro.getTimestamp()), [gyro.x, gyro.y, gyro.z], True)
        for index, source in enumerate((self.left, self.right)):
            for _ in range(8):
                frame = source.tryGet()
                if frame is None:
                    break
                active = True
                stamp = to_ns(frame.getTimestamp(dai.CameraExposureOffset.MIDDLE))
                sync.image(index, stamp, frame.getCvFrame())
        return active

    def _camera_position(self, pose):
        return (pose_matrix(pose) @ self.calibration.extrinsics[0])[:3, 3]

    def _add_pose(self, result):
        for path, key in ((self.vio_path, "pose"), (self.map_path, "map_pose")):
            if key in result:
                path.append(self._camera_position(result[key]))
                if len(path) > MAX_TRAJECTORY_POINTS:
                    del path[::2]

    def _set_landmarks(self, points):
        self.landmarks = np.asarray(points, dtype=float).reshape(-1, 3)

    def _status(self, result, tracking):
        features = sum(result.get("observations_per_camera") or [0])
        if not tracking:
            where = (
                "initializing (move the camera)"
                if result.get("active_state_count", 0) == 0
                else "too few tracked features"
            )
        elif "map_pose" in result:
            x, y, z = self._camera_position(result["map_pose"])
            where = f"map x={x:+.2f} y={y:+.2f} z={z:+.2f} m"
        else:
            where = "VIO only, not localized in the map yet"
        if "localization" in result:
            loc = result["localization"]
            outcomes = loc.get("outcomes", {})
            fixes = sum(
                outcomes.get(k, 0) for k in ("initialized", "accepted", "weak-accepted")
            )
            text = f"{where} | fixes {fixes}/{loc.get('attempts', 0)}"
            attempt = loc.get("last_attempt") or {}
            if attempt:
                text += f" | last {attempt['outcome']}, {attempt['inliers']} inliers"
            if loc.get("seconds_since_fix") is not None:
                text += (
                    f" | {loc['seconds_since_fix']:.1f} s, "
                    f"{loc['metres_since_fix']:.2f} m since fix"
                )
            return f"{text} | features {features}"
        mapper = result.get("mapper", {})
        age = result.get("correction_age_s")
        corrected = (
            f"corrected {age:.0f} s ago" if age is not None else "not corrected yet"
        )
        return (
            f"{where} | keyframes {mapper.get('keyframes', 0)}"
            f" | loop pairs {mapper.get('loop_pairs', 0)} | {corrected}"
            f" | features {features}"
        )

    def _publish(self, timestamp_ns, undistorted, result):
        stamp = timedelta(microseconds=timestamp_ns // 1000)
        # NV12 with neutral chroma: the app frontend's viewer does not decode GRAY8.
        height, width = undistorted.shape
        if self._chroma is None or self._chroma.size != width * height // 2:
            self._chroma = np.full(width * height // 2, 128, dtype=np.uint8)
        frame = dai.ImgFrame()
        frame.setType(dai.ImgFrame.Type.NV12)
        frame.setWidth(width)
        frame.setHeight(height)
        frame.setStride(width)
        frame.setData(np.concatenate((undistorted.reshape(-1), self._chroma)))
        frame.setTimestamp(stamp)
        frame.setSequenceNum(int(result.get("frame", 0)))
        self.image.send(frame)

        features = np.asarray(result.get("features", []), dtype=float).reshape(-1, 2)
        size = np.array(undistorted.shape[::-1], dtype=float)
        annotation = dai.ImgAnnotation()
        if len(features):
            points = dai.PointsAnnotation()
            points.type = dai.PointsAnnotationType.POINTS
            points.points = dai.VectorPoint2f(
                [
                    dai.Point2f(float(u), float(v), True)
                    for u, v in np.clip(features / size, 0, 1)
                ]
            )
            points.outlineColor = dai.Color(0.2, 1.0, 0.3, 1.0)
            points.thickness = 4
            annotation.points.append(points)
        text = dai.TextAnnotation()
        text.position = dai.Point2f(0.01, 0.04, True)
        text.text = self.status
        text.fontSize = 14
        text.textColor = dai.Color(1, 1, 1, 1)
        text.backgroundColor = dai.Color(0, 0, 0, 0.6)
        annotation.texts.append(text)
        annotations = dai.ImgAnnotations()
        annotations.annotations.append(annotation)
        annotations.setTimestamp(stamp)
        annotations.setSequenceNum(frame.getSequenceNum())
        self.annotations.send(annotations)

        vio = np.asarray(self.vio_path, dtype=float).reshape(-1, 3)
        mapped = np.asarray(self.map_path, dtype=float).reshape(-1, 3)
        points = np.concatenate([self.landmarks, vio, mapped]) * 1000.0
        colors = np.array(
            [LANDMARK_COLOR] * len(self.landmarks)
            + [VIO_COLOR] * len(vio)
            + [MAP_PATH_COLOR] * len(mapped),
            dtype=np.uint8,
        ).reshape(-1, 4)
        if len(mapped) and "map_pose" in result:
            colors[-1] = CURRENT_COLOR
        cloud = dai.PointCloudData()
        cloud.setPointsRGB(points.astype(np.float32), colors)
        cloud.setTimestamp(stamp)
        cloud.setSequenceNum(frame.getSequenceNum())
        self.map.send(cloud)
