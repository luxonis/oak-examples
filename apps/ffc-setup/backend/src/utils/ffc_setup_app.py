"""Stream every connected camera and report which camera sits in which port.

The app starts before a device is connected and opens one as soon as it can.
Another device can take its place without restarting the app. A pipeline that
fails to start is retried every few seconds, or at once when the user asks.
Stopping a pipeline closes its device, so every attempt opens a new connection.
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
DEVICE_SEARCH_INTERVAL_S = 2.0
CONNECTION_LOST = "Lost the connection to the device."
DEVICE_UNREACHABLE = (
    "Cannot reach the device. Check that it is turned on, connected and not used "
    "by another app."
)
# XLink states in which an RVC2 device accepts a new connection.
RVC2_FREE_STATES = (
    dai.XLinkDeviceState.X_LINK_BOOTLOADER,
    dai.XLinkDeviceState.X_LINK_UNBOOTED,
)


class FfcSetupApp:
    def __init__(
        self, address: Optional[str], visualizer: dai.RemoteConnection
    ) -> None:
        """`address` is the --device name, ID or IP; without it the first device found is used."""
        self._address = address
        self._visualizer = visualizer
        self._device: Optional[dai.Device] = None
        # The open device's identity; another device can take its place on a reconnect.
        self._device_id: Optional[str] = None
        self._platform: Optional[dai.Platform] = None
        self._product: Optional[str] = None
        self._cameras: list[Camera] = []
        self._ports: list[str] = []
        self._relay = StreamRelay(visualizer)
        self._pipeline_error: Optional[str] = None
        self._retry_requested = False
        self._waiting_for_retry = False
        self._state: dict = {}
        self._publish_state()

    def register_services(self):
        self._visualizer.registerService("Get Setup State", lambda _: self._state)
        self._visualizer.registerService("Retry Pipeline", self._request_retry)

    def run(self, should_stop: Callable[[], bool]):
        while not should_stop():
            try:
                if self._device is None:
                    self._wait_for_device(should_stop)
                elif self._device.isClosed():
                    self._reconnect(should_stop)
                if should_stop():
                    return
                self._publish_state()
                self._retry_requested = False
                self._run_pipeline(should_stop)
            except RuntimeError as error:
                # Reported to the frontend; retried after a delay or on request.
                logger.error("Pipeline failed: %s", error)
                self._pipeline_error = str(error)
                self._relay.detach()
                self._wait_for_retry(should_stop)
            finally:
                self._relay.detach()
                # Shows the streams as starting while the device reconnects.
                self._publish_state()

    def _wait_for_device(self, should_stop: Callable[[], bool]):
        """Open the first device, however long it takes to be connected."""
        while not should_stop():
            try:
                self._open_device()
                return
            except (RuntimeError, ValueError) as error:
                logger.info("Waiting for a device: %s", error)
                time.sleep(DEVICE_SEARCH_INTERVAL_S)

    def _open_device(self):
        device = self._open()
        try:
            self._use_device(device)
        except RuntimeError:
            # Close it, or the next attempt finds the device busy.
            device.close()
            raise

    def _open(self):
        """Open the --device address; without one, the previous device while it is
        still connected, else the first device found, so the user can swap devices."""
        if self._address:
            # Reopen the address the user gave: discovery by device ID may not reach it.
            return dai.Device(dai.DeviceInfo(self._address))
        if self._device_id and any(
            info.getDeviceId() == self._device_id
            for info in dai.Device.getAllAvailableDevices()
        ):
            return dai.Device(dai.DeviceInfo(self._device_id))
        return dai.Device()

    def _use_device(self, device: dai.Device):
        """Read a newly opened device, which can be another device than before.

        Camera modules can also move while the power is off, so the cameras are detected again.
        """
        # DepthAI's own reconnect would restart the old pipeline without this check.
        device.setMaxReconnectionAttempts(0)
        self._device_id = device.getDeviceId()
        self._platform = device.getPlatform()
        self._product = str(device.getProductName() or device.getDeviceName())
        logger.info("Connected to %s (%s).", self._product, self._device_id)
        self._cameras = detect_cameras(device)
        self._ports = board_ports(self._product, self._cameras)
        self._relay.add_topics(self._topic_groups())
        self._device = device
        logger.info(
            "Cameras: %s",
            # RVC2 reports no board port name.
            ", ".join(
                f"{camera.label} on {camera.port}" if camera.port else camera.label
                for camera in self._cameras
            )
            or "none",
        )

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
            while not should_stop() and not self._retry_requested:
                if not self._forward_streams(pipeline):
                    # Closing a device that lost power blocks for about a
                    # minute, so show the error before leaving this context.
                    self._pipeline_error = CONNECTION_LOST
                    self._publish_state()
                    raise RuntimeError(CONNECTION_LOST)
                time.sleep(LOOP_INTERVAL_S)

    def _forward_streams(self, pipeline: dai.Pipeline):
        """Forward the new messages; returns False once the device is lost."""
        if not pipeline.isRunning():
            return False
        pipeline.processTasks()
        try:
            self._relay.forward()
        except dai.MessageQueue.QueueException:
            # DepthAI closes the queues when it loses the device.
            return False
        return True

    def _request_retry(self, _payload):
        """Retry now; a request while the app is already reconnecting has no effect."""
        self._retry_requested = True
        return {"ok": True}

    def _wait_for_retry(self, should_stop: Callable[[], bool]):
        self._retry_requested = False
        self._waiting_for_retry = True
        self._publish_state()
        deadline = time.monotonic() + PIPELINE_RETRY_S
        while (
            not should_stop()
            and not self._retry_requested
            and time.monotonic() < deadline
        ):
            time.sleep(0.1)
        self._retry_requested = False
        self._waiting_for_retry = False

    def _reconnect(self, should_stop: Callable[[], bool]):
        """Open a device again; the previous session can take a few seconds to release it.

        Returns without a device when the app should stop.
        """
        deadline = time.monotonic() + RECONNECT_TIMEOUT_S
        if self._platform == dai.Platform.RVC2:
            self._wait_until_rvc2_is_free(deadline, should_stop)
        while not should_stop():
            try:
                self._open_device()
                return
            except (RuntimeError, ValueError) as error:
                # DepthAI raises ValueError for a busy RVC4 device.
                logger.info("Waiting for the device: %s", error)
                if time.monotonic() > deadline:
                    raise RuntimeError(DEVICE_UNREACHABLE) from error
                time.sleep(1.0)

    def _wait_until_rvc2_is_free(
        self, deadline: float, should_stop: Callable[[], bool]
    ):
        """Wait for the closed RVC2 device to reboot into its bootloader.

        Opening it before then takes the crash-dump path: on a PoE device the open
        blocks for about a minute and fails, where waiting reconnects in about 20 s.
        """
        while not should_stop() and time.monotonic() < deadline:
            if any(
                info.getDeviceId() == self._device_id and info.state in RVC2_FREE_STATES
                for info in dai.Device.getAllAvailableDevices()
            ):
                return
            time.sleep(0.5)

    def _publish_state(self):
        cameras = {camera.socket.name: camera for camera in self._cameras}
        self._state = {
            "device": None
            if self._platform is None
            else {
                "id": self._device_id,
                "product": self._product,
                "platform": self._platform.name,
            },
            "address": self._address,
            "ports": [
                _port_state(socket, cameras.get(socket)) for socket in self._ports
            ],
            "streams": self._relay.active,
            "pipelineError": self._pipeline_error,
            "waitingForRetry": self._waiting_for_retry,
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
