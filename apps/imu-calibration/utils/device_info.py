"""The camera that records the target, and the device and stored IMU calibration summary."""

from dataclasses import dataclass
from typing import List, Optional, Tuple

import depthai as dai
import numpy as np

from utils.board_config import ImuMounting

_DEFAULT_CALIBRATION = np.hstack([np.eye(3), np.zeros((3, 1))])


@dataclass(frozen=True)
class CameraSetup:
    socket: dai.CameraBoardSocket
    size: Tuple[int, int]
    matrix: np.ndarray
    distortion: np.ndarray
    fisheye: bool
    lens_position: Optional[int]  # the calibrated one, for an autofocus camera


MAX_DETECTION_WIDTH = 1280  # px; wider sensors are scaled down by a power of two


def recording_camera(
    device: dai.Device,
    calibration: dai.CalibrationHandler,
    reference: dai.CameraBoardSocket,
) -> dai.CameraBoardSocket:
    """The left or right camera when it has fixed focus and calibration linked to the IMU's camera.

    A moving lens changes the intrinsics, and the stereo pair is usually global shutter: a rolling
    shutter skews the target while the device moves.
    """
    fixed = {
        f.socket for f in device.getConnectedCameraFeatures() if not f.hasAutofocus
    }
    for socket in (dai.CameraBoardSocket.CAM_B, dai.CameraBoardSocket.CAM_C):
        if socket not in fixed:
            continue
        try:
            calibration.getCameraIntrinsics(socket)
            calibration.getCameraExtrinsics(socket, reference)
        except RuntimeError:
            continue
        return socket
    return reference


def camera_setup_for(
    device: dai.Device,
    calibration: dai.CalibrationHandler,
    socket: dai.CameraBoardSocket,
) -> CameraSetup:
    features = next(
        (f for f in device.getConnectedCameraFeatures() if f.socket == socket), None
    )
    if features is None:
        raise SystemExit(f"No camera on {socket.name}. Pick another with --camera.")
    divisor = 1
    while features.width / divisor > MAX_DETECTION_WIDTH:
        divisor *= 2
    size = (features.width // divisor // 2 * 2, features.height // divisor // 2 * 2)
    try:
        matrix = calibration.getCameraIntrinsics(socket, *size)
        distortion = calibration.getDistortionCoefficients(socket)
        model = calibration.getDistortionModel(socket)
    except RuntimeError as e:
        raise SystemExit(f"{socket.name} has no intrinsics in EEPROM: {e}")
    return CameraSetup(
        socket=socket,
        size=size,
        matrix=np.asarray(matrix, dtype=float),
        distortion=np.asarray(distortion, dtype=float),
        fisheye=model == dai.CameraModel.Fisheye,
        lens_position=calibration.getLensPosition(socket)
        if features.hasAutofocus
        else None,
    )


def read_device_info(
    device: dai.Device, mounting: ImuMounting, reference: dai.CameraBoardSocket
) -> dict:
    calibration = device.readCalibration2()
    eeprom = calibration.getEepromData()
    imu = device.getConnectedIMU()
    rotation = eeprom.imuExtrinsics.rotationMatrix
    if not np.any(rotation):  # some devices store an all-zero matrix
        rotation = None
    accelerometer = calibration.getAccelerometerCalibration() or None
    gyroscope = calibration.getGyroscopeCalibration() or None
    return {
        "name": device.getDeviceName(),
        "id": device.getDeviceId(),
        "platform": device.getPlatformAsString(),
        "productName": eeprom.productName,
        "boardName": eeprom.boardName,
        "boardRev": eeprom.boardRev,
        "imu": imu,
        "imuFirmware": str(device.getIMUFirmwareVersion()),
        "extrinsics": "flashed" if rotation else "missing",
        "accelerometer": _status(accelerometer),
        "gyroscope": _status(gyroscope),
        "socket": mounting.socket.name,
        "translationCm": [float(v) for v in mounting.translation_cm],
        "mountingSource": mounting.source,
        # Stored values; the frontend applies them to RAW samples to draw the "old" calibration.
        "calibration": {
            "rotation": rotation,
            "accelerometer": accelerometer,
            "gyroscope": gyroscope,
        },
        "rig": {
            "reference": reference.name,
            "cameras": _cameras(calibration, eeprom, reference),
            "imu": _imu_pose(calibration, reference) if rotation else None,
        },
    }


def _cameras(
    calibration: dai.CalibrationHandler,
    eeprom: dai.EepromData,
    reference: dai.CameraBoardSocket,
) -> List[dict]:
    """Stored camera poses (4x4, cm) in the frame of the reference camera."""
    cameras = []
    for socket, data in eeprom.cameraData.items():
        try:
            pose = calibration.getCameraExtrinsics(socket, reference)
        except RuntimeError:  # no extrinsics chain to the reference camera
            continue
        cameras.append(
            {
                "name": socket.name,
                "pose": pose,
                "width": data.width,
                "height": data.height,
            }
        )
    return cameras


def _imu_pose(
    calibration: dai.CalibrationHandler, reference: dai.CameraBoardSocket
) -> Optional[List[List[float]]]:
    try:
        return calibration.getImuToCameraExtrinsics(reference)
    except RuntimeError:  # stored for a camera not linked to the reference one
        return None


def _status(matrix: Optional[List[List[float]]]) -> str:
    if not matrix:
        return "missing"
    return "default" if np.allclose(matrix, _DEFAULT_CALIBRATION) else "calibrated"
