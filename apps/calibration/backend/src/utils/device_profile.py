"""What the connected device offers for calibration: cameras, stereo pairs and calibration."""

import logging
import math
from dataclasses import dataclass

import depthai as dai

logger = logging.getLogger(__name__)

CALIBRATION_SIZE_LIMIT = (1280, 800)
PREVIEW_SIZE_LIMIT = (640, 400)
CALIBRATION_FPS = {dai.Platform.RVC2: 7, dai.Platform.RVC4: 10}

SENSOR_KINDS = {
    dai.CameraSensorType.COLOR: "color",
    dai.CameraSensorType.MONO: "mono",
    dai.CameraSensorType.TOF: "tof",
    dai.CameraSensorType.THERMAL: "thermal",
}


@dataclass(frozen=True)
class Camera:
    socket: dai.CameraBoardSocket
    sensor_name: str
    kind: str
    width: int
    height: int
    has_autofocus: bool
    min_fps: float
    max_fps: float

    @property
    def is_calibratable(self):
        """Dynamic Calibration takes color and mono images only."""
        return self.kind in ("color", "mono")

    @property
    def calibration_size(self):
        return _fit(self.width, self.height, CALIBRATION_SIZE_LIMIT)

    @property
    def preview_size(self):
        return _fit(self.width, self.height, PREVIEW_SIZE_LIMIT)


class DeviceProfile:
    def __init__(self, device: dai.Device) -> None:
        self._device = device
        self.platform = device.getPlatform()
        self.device_id = device.getDeviceId()
        self.product_name = device.getProductName() or device.getDeviceName()
        self.cameras = [
            _to_camera(feature) for feature in device.getConnectedCameraFeatures()
        ]
        self.is_ffc = "FFC" in f"{self.product_name} {device.getDeviceName()}".upper()
        # Read once, before any pipeline runs: while a pipeline streams, the module
        # EEPROMs read as unavailable (DepthAI 3.12, OAK 4 FFC), so cameras known
        # only from their module dropped out of the calibration mid-session.
        self._module_optics: dict[dai.CameraBoardSocket, dai.CBACalibrationHandler] = {}
        if self.is_ffc:
            for socket in self.calibratable_sockets:
                optics = self._read_module_optics(socket)
                if optics is not None:
                    self._module_optics[socket] = optics

    @property
    def calibratable_sockets(self):
        return [camera.socket for camera in self.cameras if camera.is_calibratable]

    @property
    def tof_sockets(self):
        return [camera.socket for camera in self.cameras if camera.kind == "tof"]

    @property
    def fps(self):
        calibratable = [camera for camera in self.cameras if camera.is_calibratable]
        fps = max(
            [
                CALIBRATION_FPS[self.platform],
                *(camera.min_fps for camera in calibratable),
            ]
        )
        return min([fps, *(camera.max_fps for camera in calibratable)])

    def camera(self, socket: dai.CameraBoardSocket):
        return next(camera for camera in self.cameras if camera.socket == socket)

    def stereo_pairs(self):
        return [(pair.left, pair.right) for pair in self._device.getStereoPairs()]

    def read_calibration(self):
        """USER EEPROM calibration of the connected cameras, with camera-module optics for FFC rigs.

        OAK 4 FFC camera modules carry their own intrinsics in a CBA EEPROM. The
        device EEPROM may not hold them until a calibration is written.
        """
        calibration = self._device.readCalibration()
        data = calibration.getEepromData()
        connected = {camera.socket for camera in self.cameras}
        if not set(data.cameraData) <= connected:
            data.cameraData = {
                socket: info
                for socket, info in data.cameraData.items()
                if socket in connected
            }
            calibration = dai.CalibrationHandler(data)
        for socket, optics in self._module_optics.items():
            intrinsics, width, height = optics.getDefaultIntrinsics()
            calibration.setCameraIntrinsics(
                socket, intrinsics, dai.Size2f(width, height)
            )
            calibration.setDistortionCoefficients(
                socket, optics.getDistortionCoefficients()
            )
            calibration.setCameraType(socket, optics.getDistortionModel())
        return calibration

    def read_factory_calibration(self):
        return self._device.readFactoryCalibration()

    def sockets_with_intrinsics(self, calibration: dai.CalibrationHandler):
        stored = calibration.getEepromData().cameraData
        return [
            socket
            for socket in self.calibratable_sockets
            if socket in stored and _has_valid_intrinsics(stored[socket])
        ]

    def supports_dynamic_calibration(self, calibration: dai.CalibrationHandler):
        """RVC2 devices need distortion-corrected stereo calibrated without spec translation."""
        if self.platform != dai.Platform.RVC2:
            return True
        data = calibration.getEepromData()
        return (
            data.stereoEnableDistortionCorrection and not data.stereoUseSpecTranslation
        )

    def _read_module_optics(self, socket: dai.CameraBoardSocket):
        """The camera module's own calibration (CBA EEPROM), or None when it has none."""
        try:
            if not self._device.isCBAEepromAvailable(socket):
                return None
            optics = self._device.readCBACalibration(socket)
        except dai.EepromError as error:
            logger.info(
                "Camera module calibration unavailable for %s: %s", socket.name, error
            )
            return None
        return optics if optics.hasCalibrationData() else None


def _to_camera(feature: dai.CameraFeatures):
    kinds = [
        SENSOR_KINDS.get(sensor_type, "other") for sensor_type in feature.supportedTypes
    ]
    configs = feature.configs or []
    return Camera(
        socket=feature.socket,
        sensor_name=feature.sensorName,
        kind=kinds[0] if kinds else "other",
        width=feature.width,
        height=feature.height,
        has_autofocus=feature.hasAutofocusIC,
        min_fps=min((config.minFps for config in configs), default=1.0),
        max_fps=max((config.maxFps for config in configs), default=30.0),
    )


def _has_valid_intrinsics(info: dai.CameraInfo):
    matrix = info.intrinsicMatrix
    return (
        info.width > 0
        and info.height > 0
        and len(matrix) == 3
        and all(math.isfinite(value) for row in matrix for value in row)
        and matrix[0][0] > 0
        and matrix[1][1] > 0
    )


def _fit(width: int, height: int, limit: tuple[int, int]):
    """Largest size with the sensor's aspect ratio inside `limit` that the H.264 encoder accepts.

    The RVC2 encoder needs a width that is a multiple of 32 and a height that is a multiple of 8.
    """
    scale = min(1.0, limit[0] / width, limit[1] / height)
    fitted_width = max(32, int(width * scale) // 32 * 32)
    fitted_height = max(8, int(fitted_width * height / width) // 8 * 8)
    return fitted_width, fitted_height
