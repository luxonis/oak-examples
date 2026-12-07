"""Host node that feeds the SLAM, builds the voxel map and places the detected objects."""

import collections
import logging
import time

import depthai as dai
import numpy as np

from .mapper import Mapper
from .objects import ObjectMap
from .slam import FramePairer, OkvisRunner
from .visual import map_cloud, status_overlay

logger = logging.getLogger(__name__)

QUALITY = {0: "good", 1: "marginal", 2: "lost"}


def depth_to_points(depth_mm, K, stride):
    """Back-project a depth image [mm] to (N, 3) points [m] in its camera frame (x right, y down, z forward)."""
    d = depth_mm[::stride, ::stride].astype(np.float32) * 0.001
    v, u = np.nonzero(d > 0)
    z = d[v, u]
    u = u * stride
    v = v * stride
    x = (u - K[0, 2]) * z / K[0, 0]
    y = (v - K[1, 2]) * z / K[1, 1]
    return np.stack([x, y, z], axis=1)


class MapNode(dai.node.ThreadedHostNode):
    def __init__(self):
        super().__init__()
        self.left = self.createInput("left", blocking=False, queueSize=4)
        self.right = self.createInput("right", blocking=False, queueSize=4)
        self.imu = self.createInput("imu", blocking=False, queueSize=50)
        self.depth = self.createInput("depth", blocking=False, queueSize=2)
        self.detections = self.createInput("detections", blocking=False, queueSize=4)
        self.map_out = self.createOutput("map")
        self.status_out = self.createOutput("status")

    def build(
        self,
        left: dai.Node.Output,
        right: dai.Node.Output,
        imu: dai.Node.Output,
        depth: dai.Node.Output,
        detections: dai.Node.Output,
        slam: OkvisRunner,
        resetter,
        mapper: Mapper,
        objects: ObjectMap,
        labels: dict,
        class_names: list,
        up: np.ndarray,
        T_S_B: np.ndarray,
        cloud_fps: float,
        cloud_stride: int,
        map_fps: float,
    ) -> "MapNode":
        left.link(self.left)
        right.link(self.right)
        imu.link(self.imu)
        depth.link(self.depth)
        detections.link(self.detections)
        self.slam = slam
        self.resetter = resetter
        self.mapper = mapper
        self.objects = objects
        self.labels = labels  # label id -> name of the classes that are placed
        self.class_names = class_names
        self.seen = collections.Counter()  # detections of every class, for the log
        self.up = np.asarray(up, float)
        self.T_S_B = np.asarray(
            T_S_B, float
        )  # left camera (CAM_B) in the SLAM sensor frame
        self.left_transform = None
        self.cloud_frame_set = False
        self.cloud_period = 1.0 / cloud_fps
        self.cloud_stride = cloud_stride
        self.map_period = 1.0 / map_fps
        self.pairer = FramePairer()
        self.counts = {"frame_sets": 0, "depth": 0, "clouds_in": 0, "detection_msgs": 0}
        self._rate_mark = (time.monotonic(), dict(self.counts))
        return self

    def run(self):
        last_cloud = last_map = 0.0
        while self.isRunning():
            busy = False
            for msg in self.imu.tryGetAll():
                self.slam.send_imu(msg.packets)
                busy = True
            for side, queue in ((0, self.left), (1, self.right)):
                for frame in queue.tryGetAll():
                    if side == 0 and self.left_transform is None:
                        self.left_transform = frame.getTransformation()
                    self.pairer.add(side, frame)
                    busy = True
            pair = self.pairer.pop()
            while pair is not None:
                self.slam.send_frames(*pair)
                self.counts["frame_sets"] += 1
                pair = self.pairer.pop()

            depth = self.depth.tryGet()
            if depth is not None:
                busy = True
                self.counts["depth"] += 1
                now = time.monotonic()
                if not self.cloud_frame_set and self.left_transform is not None:
                    # The depth frame is the rectified left camera: its pose in the left camera frame.
                    T_B_D = np.array(
                        depth.getTransformation().getExtrinsicsTransformationMatrixTo(
                            self.left_transform
                        ),
                        float,
                    )
                    T_B_D[:3, 3] *= 0.01  # cm -> m
                    self.mapper.set_cloud_frame(self.T_S_B @ T_B_D)
                    self.cloud_frame_set = True
                    logger.info(
                        "Depth frame in the left camera frame: rotation %.2f deg, offset %.3f m",
                        np.degrees(
                            np.arccos(np.clip((np.trace(T_B_D[:3, :3]) - 1) / 2, -1, 1))
                        ),
                        np.linalg.norm(T_B_D[:3, 3]),
                    )
                if self.cloud_frame_set and now - last_cloud >= self.cloud_period:
                    last_cloud = now
                    K = np.array(depth.getTransformation().getIntrinsicMatrix())
                    points = depth_to_points(depth.getFrame(), K, self.cloud_stride)
                    t_ns = int(depth.getTimestamp().total_seconds() * 1e9)
                    self.mapper.add_cloud(t_ns, points)
                    self.counts["clouds_in"] += 1

            dets = self.detections.tryGet()
            if dets is not None:
                busy = True
                self.counts["detection_msgs"] += 1
                t_ns = int(dets.getTimestamp().total_seconds() * 1e9)
                for det in dets.detections:
                    self.seen[
                        self.class_names[det.label]
                        if 0 <= det.label < len(self.class_names)
                        else str(det.label)
                    ] += 1
                    if det.label in self.labels:
                        c = det.spatialCoordinates
                        self.objects.add(
                            t_ns,
                            self.labels[det.label],
                            (c.x / 1000, c.y / 1000, c.z / 1000),
                        )
                self.objects.update(self.mapper.pose_at)
                self.status_out.send(status_overlay(self.status_lines(), dets))

            now = time.monotonic()
            if now - last_map >= self.map_period:
                last_map = now
                self.objects.update(self.mapper.pose_at)
                self.map_out.send(
                    map_cloud(
                        self.mapper.map.occupied_centres(),
                        self.mapper.map.size,
                        self.mapper.trajectory(),
                        self.objects.confirmed(),
                        self.up,
                        dai.Clock.now(),
                    )
                )
            if not busy:
                time.sleep(0.002)

    def rates(self):
        """Messages per second of each input since the last call."""
        now, counts = time.monotonic(), dict(self.counts)
        then, before = self._rate_mark
        self._rate_mark = now, counts
        dt = max(now - then, 1e-3)
        return {k: round((counts[k] - before[k]) / dt, 1) for k in counts}

    def status_lines(self):
        st = self.mapper.state()
        quality = QUALITY.get(self.slam.quality, "starting")
        lines = [
            f"SLAM: {quality} ({self.slam.poses} poses)",
            f"Voxels: {st['occupied']} occupied ({st['size'] * 100:.0f} cm)",
            f"Objects placed: {self.objects.state()['objects']}",
        ]
        reset = self.resetter.status()
        return lines + [reset] if reset else lines
