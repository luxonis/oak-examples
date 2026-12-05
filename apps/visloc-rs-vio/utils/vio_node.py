"""Host node that runs visloc-rs on a stereo pair plus IMU and publishes Visualizer messages."""

import logging
import time
from datetime import timedelta
from pathlib import Path

import depthai as dai
import numpy as np

from .visloc_backend import (
    NativeEstimator,
    StereoCalibration,
    StereoImuSynchronizer,
    to_ns,
    tracking_valid,
)

logger = logging.getLogger(__name__)

TRAJECTORY_COLOR = (80, 220, 100, 255)
CURRENT_COLOR = (255, 80, 60, 255)
LANDMARK_COLOR = (120, 175, 230, 255)
MAX_TRAJECTORY_POINTS = 5000


class VislocVio(dai.node.ThreadedHostNode):
    """Pairs CAM_B/CAM_C frames with IMU samples and runs the native estimator.

    Outputs:
    - ``image``: undistorted left image the estimator tracks on (GRAY8).
    - ``annotations``: tracked features and a status line for ``image``.
    - ``map``: trajectory (green, red = current) and sparse landmarks (blue),
      in millimetres, in the left camera's frame at the first tracked pose.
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
        self.max_map_bytes = max_map_mb * 1024 * 1024
        self.origin = None  # T_world_cam0 at the first tracked frame
        self.trajectory = []
        self.landmarks = np.empty((0, 3))
        self.status = "Waiting for IMU and stereo frames"
        return self

    def run(self):
        estimator = NativeEstimator(
            self.binary, self.config, self.calibration, self.frontend, self.work_dir
        )
        logger.info(f"visloc-rs estimator started; native log: {estimator.log_path}")
        sync = StereoImuSynchronizer()
        last_report = time.monotonic()
        frames = poses = 0
        was_tracking = False
        try:
            while self.isRunning():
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
                        self._add_pose(self.calibration.camera_pose(result))
                    if "landmarks" in result.get("mapper", {}):
                        self._set_landmarks(result["mapper"]["landmarks"])
                    if tracking != was_tracking:
                        logger.info(
                            "Tracking."
                            if tracking
                            else "Not tracking: estimator not initialized or too few features."
                        )
                        was_tracking = tracking
                    self.status = self._status(result, tracking)
                    self._publish(header["timestamp_ns"], images[0], result)
                    now = time.monotonic()
                    if now - last_report >= 10:
                        map_bytes = estimator.map_bytes()
                        logger.info(
                            f"{frames / (now - last_report):.1f} frames/s processed, "
                            f"{poses} tracked poses, {len(self.landmarks)} landmarks, "
                            f"VIO {result.get('vio_ms', 0):.1f} ms, unpaired frames {sync.skipped}, "
                            f"map {map_bytes / 1e6:.0f} MB. {self.status}"
                        )
                        frames, last_report = 0, now
                        if map_bytes > self.max_map_bytes:
                            raise RuntimeError(
                                f"The sparse map reached {map_bytes / 1e6:.0f} MB; restart the app "
                                "or raise --max-map-mb."
                            )
                if not active:
                    time.sleep(0.001)
        except Exception:
            if not self.isRunning():
                return  # Output queues close while the pipeline stops.
            logger.exception("VIO stopped")
            self.stopPipeline()
            raise
        finally:
            estimator.close()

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

    def _add_pose(self, t_world_cam):
        if self.origin is None:
            self.origin = np.linalg.inv(t_world_cam)
        self.trajectory.append((self.origin @ t_world_cam)[:3, 3])
        if len(self.trajectory) > MAX_TRAJECTORY_POINTS:
            self.trajectory = self.trajectory[::2]

    def _set_landmarks(self, points):
        points = np.asarray(points, dtype=float).reshape(-1, 3)
        if self.origin is None or not len(points):
            self.landmarks = np.empty((0, 3))
            return
        self.landmarks = points @ self.origin[:3, :3].T + self.origin[:3, 3]

    def _status(self, result, tracking):
        features = sum(result.get("observations_per_camera") or [0])
        mapper = result.get("mapper", {})
        if tracking and self.trajectory:
            x, y, z = self.trajectory[-1]
            where = f"position x={x:+.2f} y={y:+.2f} z={z:+.2f} m"
        elif result.get("active_state_count", 0) == 0:
            where = "initializing (move the camera)"
        else:
            where = "too few tracked features"
        return (
            f"{where} | features {features} | keyframes {mapper.get('keyframes', 0)}"
            f" | loop pairs {mapper.get('loop_pairs', 0)}"
        )

    def _publish(self, timestamp_ns, undistorted, result):
        stamp = timedelta(microseconds=timestamp_ns // 1000)
        frame = dai.ImgFrame()
        frame.setCvFrame(undistorted, dai.ImgFrame.Type.GRAY8)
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

        trajectory = np.asarray(self.trajectory, dtype=float).reshape(-1, 3)
        points = np.concatenate([self.landmarks, trajectory]) * 1000.0
        colors = np.array(
            [LANDMARK_COLOR] * len(self.landmarks)
            + [TRAJECTORY_COLOR] * len(trajectory),
            dtype=np.uint8,
        ).reshape(-1, 4)
        if len(trajectory):
            colors[-1] = CURRENT_COLOR
        cloud = dai.PointCloudData()
        cloud.setPointsRGB(points.astype(np.float32), colors)
        cloud.setTimestamp(stamp)
        cloud.setSequenceNum(frame.getSequenceNum())
        self.map.send(cloud)
