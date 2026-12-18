from typing import cast
import collections
from dataclasses import dataclass
from typing import List

import depthai as dai
import numpy as np
from scipy.optimize import linear_sum_assignment


@dataclass
class FusedDetection:
    """One camera's detection expressed in the reference camera's coordinate system."""

    label: str
    confidence: float
    position: np.ndarray  # [x, y, z] in meters
    camera_index: int


class DetectionGroupBuffer(dai.Buffer):
    """Fused detection groups plus the pose of every camera in the reference frame."""

    def __init__(
        self, groups: List[List[FusedDetection]], camera_poses: List[np.ndarray]
    ):
        super().__init__()
        self.groups = groups
        self.camera_poses = camera_poses


class FusionManager(dai.node.HostNode):
    """Groups the detections that several calibrated devices report for the same object.

    The input is a MessageGroup from a Sync node with one SpatialImgDetections per device.
    The first device's camera is the reference coordinate system.
    """

    def __init__(self) -> None:
        super().__init__()
        self.device_ids: List[str] = []
        self.distance_threshold_m = 0.5
        self.output = self.createOutput(
            possibleDatatypes=[
                dai.Node.DatatypeHierarchy(dai.DatatypeEnum.Buffer, True)
            ]
        )

    def build(
        self,
        synced_detections: dai.Node.Output,
        device_ids: List[str],
        distance_threshold: float,
    ) -> "FusionManager":
        self.device_ids = device_ids
        self.distance_threshold_m = distance_threshold
        self.link_args(synced_detections)
        return self

    def process(self, synced_detections: dai.MessageGroup) -> None:
        # The pipeline calibration makes every transformation point at one common origin,
        # so detections can be moved between cameras of different devices.
        reference = cast(
            dai.SpatialImgDetections, synced_detections[self.device_ids[0]]
        ).getTransformation()

        detections: List[FusedDetection] = []
        camera_poses: List[np.ndarray] = []
        for camera_index, device_id in enumerate(self.device_ids):
            message = synced_detections[device_id]
            assert isinstance(message, dai.SpatialImgDetections)
            in_reference = message.transformTo(reference)
            for det in in_reference.detections:
                coords = det.spatialCoordinates
                # filter out ghost detections with z=0
                if coords.z == 0:
                    continue
                detections.append(
                    FusedDetection(
                        label=det.labelName,
                        confidence=det.confidence,
                        position=np.array([coords.x, coords.y, coords.z]) / 1000.0,
                        camera_index=camera_index,
                    )
                )
            camera_poses.append(
                np.array(
                    message.getTransformation()
                    .getExtrinsics()
                    .getExtrinsicsTransformationTo(
                        reference.getExtrinsics(), unit=dai.LengthUnit.METER
                    )
                )
            )

        groups = self._group_detections(detections)

        buffer = DetectionGroupBuffer(groups, camera_poses)
        buffer.setTimestamp(synced_detections.getTimestamp())
        buffer.setSequenceNum(synced_detections.getSequenceNum())
        self.output.send(buffer)

    def _group_detections(
        self, detections: List[FusedDetection]
    ) -> List[List[FusedDetection]]:
        """Match one camera at a time so a group cannot contain two of its detections."""
        by_label = collections.defaultdict(lambda: collections.defaultdict(list))
        for det in detections:
            by_label[det.label][det.camera_index].append(det)

        result = []
        for cameras in by_label.values():
            groups: List[List[FusedDetection]] = []
            for camera in sorted(cameras):
                incoming = cameras[camera]
                if not groups:
                    groups = [[det] for det in incoming]
                    continue

                centers = np.array(
                    [np.mean([d.position for d in group], axis=0) for group in groups]
                )
                positions = np.array([d.position for d in incoming])
                distances = np.linalg.norm(positions[:, None] - centers, axis=2)
                # Penalize an out-of-range pair more than all valid matches combined.
                valid = distances < self.distance_threshold_m
                penalty = (min(distances.shape) + 1) * self.distance_threshold_m
                rows, cols = linear_sum_assignment(np.where(valid, distances, penalty))
                matched = set()
                for row, col in zip(rows, cols):
                    if valid[row, col]:
                        groups[col].append(incoming[row])
                        matched.add(row)
                groups.extend(
                    [det] for i, det in enumerate(incoming) if i not in matched
                )

            result.extend(groups)
        return result
