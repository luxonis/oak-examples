"""Device metadata and stored camera rig summary for the frontend."""

from typing import List, Optional, Sequence

import depthai as dai


def read_device_info(
    device: dai.Device, features: Sequence[dai.CameraFeatures]
) -> dict:
    calibration = device.readCalibration2()
    eeprom = calibration.getEepromData()
    cameras = _stored_cameras(calibration, eeprom)
    reference = _pick_reference(cameras)
    return {
        "name": device.getDeviceName(),
        "id": device.getDeviceId(),
        "platform": device.getPlatformAsString(),
        "productName": eeprom.productName or "",
        "boardName": eeprom.boardName or "",
        "boardRev": eeprom.boardRev or "",
        "cameraCount": len(
            [
                f
                for f in features
                if f.supportedTypes
                and f.supportedTypes[0]
                in (dai.CameraSensorType.COLOR, dai.CameraSensorType.MONO)
            ]
        ),
        "eepromCalibrated": len(cameras) > 0,
        "rig": {
            "reference": reference,
            "cameras": _rig_cameras(calibration, eeprom, reference) if reference else [],
        },
    }


def _stored_cameras(
    calibration: dai.CalibrationHandler, eeprom: dai.EepromData
) -> List[dai.CameraBoardSocket]:
    out = []
    for socket in eeprom.cameraData:
        try:
            calibration.getDefaultIntrinsics(socket)
        except RuntimeError:
            continue
        out.append(socket)
    return out


def _pick_reference(
    sockets: List[dai.CameraBoardSocket],
) -> Optional[str]:
    if not sockets:
        return None
    names = {s.name for s in sockets}
    for pref in ("CAM_B", "CAM_A", "CAM_C"):
        if pref in names:
            return pref
    return sorted(names)[0]


def _rig_cameras(
    calibration: dai.CalibrationHandler,
    eeprom: dai.EepromData,
    reference_name: str,
) -> List[dict]:
    ref_socket = getattr(dai.CameraBoardSocket, reference_name)
    out = []
    for socket, data in eeprom.cameraData.items():
        try:
            pose = calibration.getCameraExtrinsics(socket, ref_socket)
        except RuntimeError:
            continue
        out.append(
            {
                "socket": socket.name,
                "name": socket.name,
                "pose": pose,
                "width": int(data.width or 640),
                "height": int(data.height or 400),
            }
        )
    return out
