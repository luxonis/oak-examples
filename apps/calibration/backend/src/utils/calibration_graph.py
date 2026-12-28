"""Extrinsics graph operations on depthai calibration handlers.

Dynamic Calibration solves one group of cameras at a time. These helpers scope a
full-rig calibration to that group before the solve, and merge the solved group
back into the full rig before it is flashed.
"""

import math
from typing import AbstractSet

import depthai as dai

IDENTITY_ROTATION = [[1.0, 0.0, 0.0], [0.0, 1.0, 0.0], [0.0, 0.0, 1.0]]


class CalibrationGraphError(Exception):
    """The calibration cannot be used for the requested cameras."""


class MissingCalibrationLink(CalibrationGraphError):
    """The calibration does not connect the requested cameras."""


class InvalidCalibrationLinks(CalibrationGraphError):
    """A stored extrinsics link is malformed."""


def for_group(
    calibration: dai.CalibrationHandler, sockets: list[dai.CameraBoardSocket]
):
    """Return a calibration with only `sockets`, chained in order to an AUTO root.

    The DynamicCalibration node caches this chain at startup. Calibration of
    excluded cameras, and every rig reference to them, must be removed, or the
    node fails to start.
    """
    scoped = for_sockets(calibration, frozenset(sockets))
    require_links(scoped)
    data = calibration.eepromToJson()
    camera_data = dict(data["cameraData"])
    replacement = dai.CalibrationHandler()
    for source, destination in zip(sockets, sockets[1:]):
        _set_extrinsics_from(replacement, scoped, source, destination)
    _set_roots(replacement, sockets[-1:])
    for socket, value in replacement.eepromToJson()["cameraData"]:
        camera_data[socket]["extrinsics"] = value["extrinsics"]
    data["cameraData"] = [
        [socket.value, camera_data[socket.value]] for socket in sockets
    ]
    remove_stale_rig_references(data)
    return dai.CalibrationHandler.fromJson(data)


def merge_result(original: dai.CalibrationHandler, result: dai.CalibrationHandler):
    """Merge a Dynamic Calibration result, anchored at the result's own root camera."""
    solved = dict(result.eepromToJson()["cameraData"])
    root = next(
        socket
        for socket, data in solved.items()
        if data["extrinsics"]["toCameraSocket"] == dai.CameraBoardSocket.AUTO.value
    )
    return merge_group_result(original, result, dai.CameraBoardSocket(root))


def merge_group_result(
    original: dai.CalibrationHandler,
    result: dai.CalibrationHandler,
    anchor: dai.CameraBoardSocket,
):
    """Merge a solved group into the full rig, keeping cameras outside it unchanged."""
    require_links(original)
    require_links(result)
    calibration = original.eepromToJson()
    camera_data = dict(calibration["cameraData"])
    solved = dict(result.eepromToJson()["cameraData"])
    anchor_path = _get_path(camera_data, anchor.value)[0]
    connected = {
        socket
        for socket in camera_data
        if set(_get_path(camera_data, socket)[0]) & set(anchor_path)
    }
    untouched = {
        socket: data for socket, data in camera_data.items() if socket not in connected
    }
    replacement = dai.CalibrationHandler()
    _set_roots(replacement, [anchor])
    for socket in connected | set(solved):
        if socket == anchor.value:
            continue
        handler = result if socket in solved else original
        _set_extrinsics_from(
            replacement, handler, dai.CameraBoardSocket(socket), anchor
        )
    camera_data.update(solved)
    for socket, data in replacement.eepromToJson()["cameraData"]:
        camera_data[socket]["extrinsics"] = data["extrinsics"]
    calibration["cameraData"] = [[socket, data] for socket, data in camera_data.items()]
    merged = reconcile(
        dai.CalibrationHandler.fromJson(calibration),
        {dai.CameraBoardSocket(socket) for socket in camera_data},
    ).eepromToJson()
    merged["cameraData"] = [
        [socket, untouched.get(socket, data)] for socket, data in merged["cameraData"]
    ]
    return dai.CalibrationHandler.fromJson(merged)


def reconcile(
    calibration: dai.CalibrationHandler, sockets: AbstractSet[dai.CameraBoardSocket]
):
    """Rewrite each connected component of the extrinsics graph as one chain to its lowest socket."""
    calibration_json = calibration.eepromToJson()
    camera_data = dict(calibration_json["cameraData"])
    replacement = dai.CalibrationHandler()
    for group in _connected_components(camera_data, sockets):
        root = min(group, key=lambda item: item.value)
        chain = [*sorted(group - {root}, key=lambda item: item.value), root]
        try:
            source = for_sockets(calibration, group)
            require_links(source)
            for left, right in zip(chain, chain[1:]):
                _set_extrinsics_from(replacement, source, left, right)
        except MissingCalibrationLink:
            _set_roots(replacement, chain)
            continue
        _set_roots(replacement, chain[-1:])
    entries = []
    for socket, data in replacement.eepromToJson()["cameraData"]:
        if socket in camera_data:
            original = camera_data[socket]
            if (
                original["extrinsics"]["toCameraSocket"]
                == data["extrinsics"]["toCameraSocket"]
            ):
                data = original
            else:
                data = {**original, "extrinsics": data["extrinsics"]}
        entries.append([socket, data])
    calibration_json["cameraData"] = entries
    remove_stale_rig_references(calibration_json)
    return dai.CalibrationHandler.fromJson(calibration_json)


def for_sockets(
    calibration: dai.CalibrationHandler, sockets: AbstractSet[dai.CameraBoardSocket]
):
    """Keep every camera's optics, but cut extrinsics links outside the paths between `sockets`."""
    calibration_json = calibration.eepromToJson()
    camera_data = dict(calibration_json["cameraData"])
    paths = {}
    cycles = set()
    for socket in sockets:
        path, cycle = _get_path(camera_data, socket.value)
        paths[socket.value] = path
        cycles.update(cycle)
    anchor = min(paths)
    common_sockets = set(paths[anchor]).intersection(*map(set, paths.values()))
    if not common_sockets:
        require_links(calibration)
        raise MissingCalibrationLink(
            "The cameras do not share a calibration reference."
        )
    root = next(socket for socket in paths[anchor] if socket in common_sockets)
    dependencies = {
        socket for path in paths.values() for socket in path[: path.index(root) + 1]
    }
    if dependencies & cycles:
        raise MissingCalibrationLink("The camera links contain an extrinsics cycle.")
    replacement = dai.CalibrationHandler()
    _set_roots(replacement, [dai.CameraBoardSocket(root)])
    root_extrinsics = replacement.eepromToJson()["cameraData"][0][1]["extrinsics"]
    for socket, data in camera_data.items():
        if socket == root or socket not in dependencies:
            data["extrinsics"].update(
                {
                    key: value
                    for key, value in root_extrinsics.items()
                    if key != "lengthUnit"
                }
            )
    return dai.CalibrationHandler.fromJson(calibration_json)


def get_transform(
    calibration: dai.CalibrationHandler,
    source: dai.CameraBoardSocket,
    destination: dai.CameraBoardSocket,
    use_spec_translation: bool = False,
):
    """Return the 4x4 transform from `source` to `destination` in centimeters."""
    try:
        return calibration.getCameraExtrinsics(
            source, destination, use_spec_translation, dai.LengthUnit.CENTIMETER
        )
    except RuntimeError as error:
        raise MissingCalibrationLink(
            f"Calibration does not connect {source.name} to {destination.name}."
        ) from error


def require_links(calibration: dai.CalibrationHandler):
    errors = link_errors(calibration)
    if errors:
        raise InvalidCalibrationLinks(" ".join(errors))


def link_errors(calibration: dai.CalibrationHandler):
    camera_data = dict(calibration.eepromToJson()["cameraData"])
    errors = []
    for source, data in camera_data.items():
        extrinsics = data["extrinsics"]
        destination = extrinsics["toCameraSocket"]
        if destination == dai.CameraBoardSocket.AUTO.value:
            continue
        label = (
            f"Calibration link from {dai.CameraBoardSocket(source).name}"
            f" to {dai.CameraBoardSocket(destination).name}"
        )
        rotation = extrinsics["rotationMatrix"]
        if (
            len(rotation) != 3
            or any(len(row) != 3 for row in rotation)
            or not all(math.isfinite(value) for row in rotation for value in row)
        ):
            errors.append(f"{label} has an invalid rotation matrix.")
        for key in ("translation", "specTranslation"):
            if not all(
                math.isfinite(extrinsics[key][axis]) for axis in ("x", "y", "z")
            ):
                errors.append(f"{label} has a non-finite {key}.")
        if destination not in camera_data:
            errors.append(f"{label} points to a camera without calibration data.")
    return errors


def remove_stale_rig_references(calibration: dict):
    """Reset rectification, IMU, housing and vertical references to cameras no longer in `cameraData`."""
    sockets = {socket for socket, _ in calibration["cameraData"]}
    defaults = dai.CalibrationHandler().eepromToJson()
    rectification = calibration["stereoRectificationData"]
    if any(
        value not in sockets and value not in (-1, 255)
        for value in (
            rectification["leftCameraSocket"],
            rectification["rightCameraSocket"],
        )
    ):
        calibration["stereoRectificationData"] = defaults["stereoRectificationData"]
    for key in ("imuExtrinsics", "housingExtrinsics"):
        destination = calibration[key]["toCameraSocket"]
        if (
            destination != dai.CameraBoardSocket.AUTO.value
            and destination not in sockets
        ):
            calibration[key] = defaults[key]
    if calibration["verticalCameraSocket"] not in sockets:
        calibration["verticalCameraSocket"] = dai.CameraBoardSocket.AUTO.value


def _connected_components(
    camera_data: dict, sockets: AbstractSet[dai.CameraBoardSocket]
):
    components: list[set[dai.CameraBoardSocket]] = []
    paths = {}
    for socket in sorted(sockets, key=lambda item: item.name):
        path, cycle = _get_path(camera_data, socket.value)
        paths[socket] = set(path) if not cycle else {socket.value}
        matching = [
            group
            for group in components
            if any(paths[socket] & paths[member] for member in group)
        ]
        group = {socket}
        for match in matching:
            group.update(match)
            components.remove(match)
        components.append(group)
    return components


def _set_extrinsics_from(
    target: dai.CalibrationHandler,
    source_calibration: dai.CalibrationHandler,
    source: dai.CameraBoardSocket,
    destination: dai.CameraBoardSocket,
):
    transform = get_transform(source_calibration, source, destination, False)
    specification = get_transform(source_calibration, source, destination, True)
    target.setCameraExtrinsics(
        source,
        destination,
        [row[:3] for row in transform[:3]],
        [row[3] for row in transform[:3]],
        [row[3] for row in specification[:3]],
    )


def _set_roots(
    calibration: dai.CalibrationHandler, sockets: list[dai.CameraBoardSocket]
):
    for socket in sockets:
        calibration.setCameraExtrinsics(
            socket,
            dai.CameraBoardSocket.AUTO,
            IDENTITY_ROTATION,
            [0.0, 0.0, 0.0],
            [0.0, 0.0, 0.0],
        )


def _get_path(camera_data: dict, socket: int):
    path = []
    current = socket
    while current in camera_data:
        if current in path:
            return path, set(path[path.index(current) :])
        path.append(current)
        current = camera_data[current]["extrinsics"]["toCameraSocket"]
    return path, set()
