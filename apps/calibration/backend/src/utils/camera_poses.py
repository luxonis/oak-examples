"""Approximate camera poses entered by the user for an FFC rig.

A new FFC rig has camera intrinsics but no extrinsics, so Dynamic Calibration
cannot tell which cameras overlap. The user enters each camera's measured position
and rough orientation relative to another camera. These are written to the device
as a starting point, and Dynamic Calibration then refines them with
`keepCameraCenters=False`. It cannot recover the scale from images, so the
distances between cameras must be measured.
"""

import math
from collections import Counter
from dataclasses import dataclass
from typing import AbstractSet, Optional

import depthai as dai

from .calibration_graph import IDENTITY_ROTATION, get_transform, link_errors, reconcile

Matrix = list[list[float]]


class InvalidCameraPoses(Exception):
    """The entered poses cannot be written to the device."""


@dataclass(frozen=True)
class CameraPose:
    """Pose of a camera in the coordinate frame of `parent`, in centimeters and degrees."""

    parent: dai.CameraBoardSocket
    translation: tuple[float, float, float]
    rotation_deg: tuple[float, float, float]

    @staticmethod
    def from_request(data: dict):
        translation = data["translation"]
        rotation = data["rotation"]
        return CameraPose(
            parent=dai.CameraBoardSocket.__members__[data["parent"]],
            translation=(
                float(translation["x"]),
                float(translation["y"]),
                float(translation["z"]),
            ),
            rotation_deg=(
                float(rotation["roll"]),
                float(rotation["pitch"]),
                float(rotation["yaw"]),
            ),
        )

    @property
    def rotation_matrix(self):
        return euler_to_rotation(*self.rotation_deg)

    def to_json(self):
        x, y, z = self.translation
        roll, pitch, yaw = self.rotation_deg
        return {
            "parent": self.parent.name,
            "translation": {"x": x, "y": y, "z": z},
            "rotation": {"roll": roll, "pitch": pitch, "yaw": yaw},
        }


def euler_to_rotation(roll: float, pitch: float, yaw: float) -> Matrix:
    """Rotation Rz(yaw) * Ry(pitch) * Rx(roll), matching the Viewer's ZYX Euler order."""
    x, y, z = (math.radians(value) for value in (roll, pitch, yaw))
    cx, sx, cy, sy, cz, sz = (
        math.cos(x),
        math.sin(x),
        math.cos(y),
        math.sin(y),
        math.cos(z),
        math.sin(z),
    )
    return [
        [cz * cy, cz * sy * sx - sz * cx, cz * sy * cx + sz * sx],
        [sz * cy, sz * sy * sx + cz * cx, sz * sy * cx - cz * sx],
        [-sy, cy * sx, cy * cx],
    ]


def rotation_to_euler(rotation: Matrix) -> tuple[float, float, float]:
    """Roll, pitch and yaw in degrees of a rotation built by `euler_to_rotation`."""
    pitch = math.asin(max(-1.0, min(1.0, -rotation[2][0])))
    if math.isclose(math.cos(pitch), 0.0, abs_tol=1e-6):
        # Gimbal lock: only roll + yaw is defined, so the whole turn goes to yaw.
        roll, yaw = 0.0, math.atan2(-rotation[0][1], rotation[1][1])
    else:
        roll = math.atan2(rotation[2][1], rotation[2][2])
        yaw = math.atan2(rotation[1][0], rotation[0][0])
    return tuple(math.degrees(value) for value in (roll, pitch, yaw))


def stored_poses(
    calibration: dai.CalibrationHandler, sockets: AbstractSet[dai.CameraBoardSocket]
) -> tuple[Optional[dai.CameraBoardSocket], dict[dai.CameraBoardSocket, CameraPose]]:
    """Poses already stored between `sockets`, and the camera most of them lead to.

    The pose editor starts from these, so cameras that are already linked keep
    their poses and only the unlinked cameras need new values. Each linked group
    is read as one chain to its lowest socket, as `reconcile` writes it.
    """
    if link_errors(calibration):
        return None, {}
    linked = reconcile(calibration, sockets)
    poses = {}
    for value, data in linked.eepromToJson()["cameraData"]:
        socket = dai.CameraBoardSocket(value)
        parent = dai.CameraBoardSocket(data["extrinsics"]["toCameraSocket"])
        if socket not in sockets or parent not in sockets:
            continue
        transform = get_transform(linked, socket, parent)
        translation = tuple(_rounded(row[3]) for row in transform[:3])
        if math.hypot(*translation) == 0:
            continue
        rotation = rotation_to_euler([row[:3] for row in transform[:3]])
        poses[socket] = CameraPose(
            parent=parent,
            translation=translation,
            rotation_deg=tuple(_rounded(angle) for angle in rotation),
        )
    roots = Counter(_root(socket, poses) for socket in poses)
    reference = min(roots, key=lambda root: (-roots[root], root.value), default=None)
    return reference, poses


def camera_intrinsics(
    calibration: dai.CalibrationHandler, sockets: list[dai.CameraBoardSocket]
):
    """Pinhole intrinsics at the calibrated resolution, for the view cones of the sensor view."""
    stored = calibration.getEepromData().cameraData
    intrinsics = {}
    for socket in sockets:
        info = stored[socket]
        matrix = info.intrinsicMatrix
        intrinsics[socket] = {
            "fx": matrix[0][0],
            "fy": matrix[1][1],
            "cx": matrix[0][2],
            "cy": matrix[1][2],
            "width": info.width,
            "height": info.height,
        }
    return intrinsics


def _root(
    socket: dai.CameraBoardSocket, poses: dict[dai.CameraBoardSocket, CameraPose]
):
    while socket in poses:
        socket = poses[socket].parent
    return socket


def _rounded(value: float):
    """Two decimals, without float32 noise or a negative zero."""
    return round(value, 2) + 0.0


def apply_camera_poses(
    calibration: dai.CalibrationHandler,
    root: dai.CameraBoardSocket,
    poses: dict[dai.CameraBoardSocket, CameraPose],
):
    """Replace every camera link in `calibration` with the entered poses, chained to `root`."""
    _validate(calibration, root, poses)
    normalized = _normalize(root, poses)
    for socket in calibration.getEepromData().cameraData:
        calibration.setCameraExtrinsics(
            socket, dai.CameraBoardSocket.AUTO, IDENTITY_ROTATION, [0.0] * 3, [0.0] * 3
        )
    for socket, (destination, transform) in normalized.items():
        translation = [row[3] for row in transform[:3]]
        calibration.setCameraExtrinsics(
            socket,
            destination,
            [row[:3] for row in transform[:3]],
            translation,
            translation,
        )
    return calibration


def _validate(
    calibration: dai.CalibrationHandler,
    root: dai.CameraBoardSocket,
    poses: dict[dai.CameraBoardSocket, CameraPose],
):
    sockets = set(calibration.getEepromData().cameraData)
    if root not in sockets:
        raise InvalidCameraPoses(
            f"{root.name} has no intrinsics, so it cannot be the reference camera."
        )
    unknown = sorted(socket.name for socket in set(poses) - sockets)
    if unknown:
        raise InvalidCameraPoses(
            f"{', '.join(unknown)} {'has' if len(unknown) == 1 else 'have'} no intrinsic calibration, so the poses cannot be saved."
        )
    if root in poses:
        raise InvalidCameraPoses(
            f"{root.name} is the reference camera and must not have a pose."
        )
    missing = sorted(socket.name for socket in sockets - {root} - set(poses))
    if missing:
        raise InvalidCameraPoses(
            f"Enter a pose for every camera except {root.name}. Missing: {', '.join(missing)}."
        )
    for socket, pose in poses.items():
        if not all(
            math.isfinite(value) for value in (*pose.translation, *pose.rotation_deg)
        ):
            raise InvalidCameraPoses(
                f"The pose of {socket.name} must contain finite numbers."
            )
        if math.isclose(math.hypot(*pose.translation), 0.0, abs_tol=1e-9):
            raise InvalidCameraPoses(
                f"The translation of {socket.name} must not be zero."
            )
        if pose.parent not in sockets or pose.parent == socket:
            raise InvalidCameraPoses(
                f"{socket.name} must be placed relative to another calibrated camera."
            )
        _require_path_to_root(socket, root, poses)


def _require_path_to_root(
    socket: dai.CameraBoardSocket,
    root: dai.CameraBoardSocket,
    poses: dict[dai.CameraBoardSocket, CameraPose],
):
    visited = {socket}
    current = poses[socket].parent
    while current != root:
        if current in visited:
            raise InvalidCameraPoses(
                f"The poses of {socket.name} form a cycle. Every camera must lead to {root.name}."
            )
        visited.add(current)
        current = poses[current].parent


def _normalize(
    root: dai.CameraBoardSocket, poses: dict[dai.CameraBoardSocket, CameraPose]
):
    """Chain the cameras in socket order to `root`, as the Viewer stores them."""
    to_root = {root: _identity()}
    while len(to_root) <= len(poses):
        for socket, pose in poses.items():
            if socket not in to_root and pose.parent in to_root:
                to_root[socket] = _multiply(to_root[pose.parent], _to_transform(pose))
    chain = [*sorted(poses, key=lambda socket: socket.value), root]
    return {
        source: (destination, _multiply(_invert(to_root[destination]), to_root[source]))
        for source, destination in zip(chain, chain[1:])
    }


def _identity() -> Matrix:
    return [[1.0 if row == column else 0.0 for column in range(4)] for row in range(4)]


def _to_transform(pose: CameraPose) -> Matrix:
    rotation = pose.rotation_matrix
    return [[*rotation[row], pose.translation[row]] for row in range(3)] + [
        [0.0, 0.0, 0.0, 1.0]
    ]


def _multiply(left: Matrix, right: Matrix) -> Matrix:
    return [
        [
            sum(left[row][index] * right[index][column] for index in range(4))
            for column in range(4)
        ]
        for row in range(4)
    ]


def _invert(transform: Matrix) -> Matrix:
    rotation_t = [[transform[column][row] for column in range(3)] for row in range(3)]
    translation = [transform[row][3] for row in range(3)]
    return [
        [
            *rotation_t[row],
            -sum(rotation_t[row][column] * translation[column] for column in range(3)),
        ]
        for row in range(3)
    ] + [[0.0, 0.0, 0.0, 1.0]]
