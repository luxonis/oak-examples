"""Which camera sits in which port of the device, and how to preview it."""

import logging
from dataclasses import dataclass
from typing import Optional

import depthai as dai

logger = logging.getLogger(__name__)

PREVIEW_SIZE_LIMIT = (800, 600)
PREVIEW_FPS = 15.0

SENSOR_KINDS = {
    dai.CameraSensorType.COLOR: "color",
    dai.CameraSensorType.MONO: "mono",
    dai.CameraSensorType.TOF: "tof",
    dai.CameraSensorType.THERMAL: "thermal",
}
STREAMABLE_KINDS = ("color", "mono")

# DepthAI reports only the ports that hold a camera. These lists let the app
# show the empty ports of known FFC boards too.
BOARD_PORTS = {
    "OAK-4-FFC": ("CAM_A", "CAM_B", "CAM_C", "CAM_D", "CAM_E"),
}


@dataclass(frozen=True)
class Camera:
    socket: dai.CameraBoardSocket
    port: str
    sensor_name: str
    module: Optional[str]
    kind: str
    width: int
    height: int
    has_autofocus: bool
    min_fps: float
    max_fps: float

    @property
    def streamable(self):
        return self.kind in STREAMABLE_KINDS

    @property
    def label(self):
        return f"{self.socket.name} · {self.sensor_name}"

    @property
    def preview_size(self):
        return _fit(self.width, self.height, PREVIEW_SIZE_LIMIT)

    @property
    def preview_fps(self):
        return max(self.min_fps, min(PREVIEW_FPS, self.max_fps))


def detect_cameras(device: dai.Device):
    board = device.readCalibrationOrDefault().getEepromData().boardName
    return [
        _to_camera(feature, _module_name(device, feature.socket, board))
        for feature in sorted(
            device.getConnectedCameraFeatures(),
            key=lambda feature: feature.socket.value,
        )
    ]


def board_ports(product_name: str, cameras: list[Camera]):
    """Socket names of every port: the board's known ports, or the connected cameras."""
    connected = [camera.socket.name for camera in cameras]
    known = BOARD_PORTS.get(product_name, ())
    return [*known, *(socket for socket in connected if socket not in known)]


def _to_camera(feature: dai.CameraFeatures, module: Optional[str]):
    kinds = [
        SENSOR_KINDS.get(sensor_type, "other") for sensor_type in feature.supportedTypes
    ]
    configs = feature.configs or []
    # The narrowest frame-rate range every sensor mode supports, so the preview
    # frame rate is valid whichever mode the camera picks for the preview size.
    return Camera(
        socket=feature.socket,
        port=feature.name,
        sensor_name=feature.sensorName,
        module=module,
        kind=kinds[0] if kinds else "other",
        width=feature.width,
        height=feature.height,
        has_autofocus=feature.hasAutofocus,
        min_fps=max((config.minFps for config in configs), default=1.0),
        max_fps=min((config.maxFps for config in configs), default=30.0),
    )


def _module_name(device: dai.Device, socket: dai.CameraBoardSocket, board: str):
    """Product name stored on the camera module, such as OAK-FFC-V2-IMX586-FF.

    Reading a module without its own EEPROM returns the device's calibration, so
    a name from the device's own board is not the module's.
    """
    try:
        if not device.isCBAEepromAvailable(socket):
            return None
        data = device.readCBACalibration(socket).getEepromData()
    except (RuntimeError, dai.EepromError) as error:
        logger.info("No camera module information for %s: %s", socket.name, error)
        return None
    if not data.productName or data.boardName == board:
        return None
    return data.productName


def _fit(width: int, height: int, limit: tuple[int, int]):
    """Largest size with the sensor's aspect ratio inside `limit` that the H.264 encoder accepts.

    The RVC2 encoder needs a width that is a multiple of 32 and a height that is a multiple of 8.
    """
    scale = min(1.0, limit[0] / width, limit[1] / height)
    fitted_width = max(32, int(width * scale) // 32 * 32)
    fitted_height = max(8, int(fitted_width * height / width) // 8 * 8)
    return fitted_width, fitted_height
