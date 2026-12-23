"""Stream every connected camera and report which camera sits in which port.

A pipeline that fails to start is retried every few seconds, or at once when the
user asks. Stopping a pipeline closes its device, so every attempt opens a new
connection.
"""

import logging
import time
from typing import Callable, Optional

import depthai as dai

from .camera_ports import Camera, board_ports, detect_cameras
from .setup_pipeline import SetupPipeline, label_topic
from .stream_relay import StreamRelay

logger = logging.getLogger(__name__)

LOOP_INTERVAL_S = 0.02
PIPELINE_RETRY_S = 5.0
RECONNECT_TIMEOUT_S = 60.0
# XLink states in which an RVC2 device accepts a new connection.
RVC2_FREE_STATES = (
    dai.XLinkDeviceState.X_LINK_BOOTLOADER,
    dai.XLinkDeviceState.X_LINK_UNBOOTED,
)


class FfcSetupApp:
    def __init__(
        self,
        device: dai.Device,
        reopen_device: Callable[[], dai.Device],
        visualizer: dai.RemoteConnection,
    ) -> None:
        self._reopen_device = reopen_device
        self._visualizer = visualizer
        self._device = device
        self._device_id = device.getDeviceId()
        self._platform = device.getPlatform()
        self._product = device.getProductName() or device.getDeviceName()
        # Camera modules can only be changed with the power off, so the cameras
        # found at startup stay valid across reconnects.
        self._cameras = detect_cameras(device)
        self._ports = board_ports(self._product, self._cameras)
        self._relay = StreamRelay(visualizer, self._topic_groups())
        self._pipeline_error: Optional[str] = None
        self._retry_requested = False
        self._state: dict = {}
        logger.info(
            "Cameras: %s",
            ", ".join(f"{camera.label} on {camera.port}" for camera in self._cameras)
            or "none",
        )

    def register_services(self):
        self._visualizer.registerService("Get Setup State", lambda _: self._state)
        self._visualizer.registerService("Retry Pipeline", self._request_retry)

    def run(self, should_stop: Callable[[], bool]):
        while not should_stop():
            self._retry_requested = False
            try:
                if self._device.isClosed():
                    self._reconnect()
                self._publish_state()
                self._run_pipeline(should_stop)
            except RuntimeError as error:
                # Reported to the frontend; retried after a delay or on request.
                logger.error("Pipeline failed: %s", error)
                self._pipeline_error = str(error)
                self._relay.detach()
                self._publish_state()
                self._wait_for_retry(should_stop)
            finally:
                self._relay.detach()
                # Shows the streams as starting while the device reconnects.
                self._publish_state()

    def _topic_groups(self):
        """Every topic the pipeline can feed, mapped to its camera's panel."""
        topics = {}
        for camera in self._cameras:
            if camera.streamable:
                topics[camera.socket.name] = camera.socket.name
                topics[label_topic(camera)] = camera.socket.name
        return topics

    def _run_pipeline(self, should_stop: Callable[[], bool]):
        with dai.Pipeline(self._device) as pipeline:
            setup = SetupPipeline(pipeline, self._cameras)
            self._relay.attach(setup.topics)
            pipeline.start()
            logger.info("Pipeline started.")
            self._pipeline_error = None
            self._publish_state()
            while (
                pipeline.isRunning() and not should_stop() and not self._retry_requested
            ):
                pipeline.processTasks()
                self._relay.forward()
                time.sleep(LOOP_INTERVAL_S)

    def _request_retry(self, _payload):
        self._retry_requested = True
        return {"ok": True}

    def _wait_for_retry(self, should_stop: Callable[[], bool]):
        deadline = time.monotonic() + PIPELINE_RETRY_S
        while (
            not should_stop()
            and not self._retry_requested
            and time.monotonic() < deadline
        ):
            time.sleep(0.1)

    def _reconnect(self):
        """Open the device again; the previous session can take a few seconds to release it."""
        deadline = time.monotonic() + RECONNECT_TIMEOUT_S
        if self._platform == dai.Platform.RVC2:
            self._wait_until_rvc2_is_free(deadline)
        while True:
            try:
                self._device = self._reopen_device()
                return
            except (RuntimeError, ValueError) as error:
                if time.monotonic() > deadline:
                    raise
                logger.info("Waiting for the device: %s", error)
                time.sleep(1.0)

    def _wait_until_rvc2_is_free(self, deadline: float):
        """Wait for the closed RVC2 device to reboot into its bootloader.

        Opening it before then takes the crash-dump path: on a PoE device the open
        blocks for about a minute and fails, where waiting reconnects in about 20 s.
        """
        while time.monotonic() < deadline:
            if any(
                info.getDeviceId() == self._device_id and info.state in RVC2_FREE_STATES
                for info in dai.Device.getAllAvailableDevices()
            ):
                return
            time.sleep(0.5)

    def _publish_state(self):
        cameras = {camera.socket.name: camera for camera in self._cameras}
        self._state = {
            "device": {
                "id": self._device_id,
                "product": self._product,
                "platform": self._platform.name,
            },
            "ports": [
                _port_state(socket, cameras.get(socket)) for socket in self._ports
            ],
            "streams": self._relay.active,
            "pipelineError": self._pipeline_error,
        }


def _port_state(socket: str, camera: Optional[Camera]):
    if camera is None:
        return {"socket": socket, "camera": None}
    width, height = camera.preview_size
    return {
        "socket": socket,
        "camera": {
            "port": camera.port,
            "sensor": camera.sensor_name,
            "module": camera.module,
            "kind": camera.kind,
            "width": camera.width,
            "height": camera.height,
            "autofocus": camera.has_autofocus,
            "streamable": camera.streamable,
            "preview": {
                "width": width,
                "height": height,
                "fps": round(camera.preview_fps, 1),
            },
        },
    }
