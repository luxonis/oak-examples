"""Calibration workflow: which cameras to calibrate, running checks, flashing and restoring.

Frontend services only queue commands and read a state snapshot. All device
access, including pipeline restarts and EEPROM writes, happens on the main loop.
Stopping a pipeline closes its device, so every pipeline gets a new connection.
Another device can take the place of a lost one without restarting the app.
"""

import logging
import queue
import time
from pathlib import Path
from typing import Callable, Optional

import depthai as dai

from .calibration_graph import (
    CalibrationGraphError,
    for_group,
    link_errors,
    merge_result,
    reconcile,
)
from .calibration_history import CalibrationHistory
from .calibration_pipeline import DEPTH_TOPIC, OVERLAY_SUFFIX, CalibrationPipeline
from .calibration_quality import summarize
from .calibration_writer import (
    CAMERA_FIELDS,
    RESTORE_FIELDS,
    CalibrationWriteFailed,
    CalibrationWriter,
)
from .camera_poses import (
    CameraPose,
    InvalidCameraPoses,
    apply_camera_poses,
    camera_intrinsics,
    stored_poses,
)
from .device_profile import DeviceProfile
from .dynamic_calibration_runner import DynamicCalibrationRunner, RunFailure, RunResult
from .overlap_planner import OverlapPlanner
from .stream_relay import StreamRelay

logger = logging.getLogger(__name__)

LOOP_INTERVAL_S = 0.02
PIPELINE_RETRY_S = 5.0
RECONNECT_TIMEOUT_S = 60.0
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


class CommandRejected(Exception):
    """A frontend command is not valid in the current state."""


class CalibrationApp:
    def __init__(
        self,
        device: dai.Device,
        address: Optional[str],
        visualizer: dai.RemoteConnection,
        storage: Path,
    ) -> None:
        """`address` is the --device name, ID or IP; `storage` holds each device's history."""
        self._address = address
        self._visualizer = visualizer
        self._storage = storage
        self._device_id: Optional[str] = None
        self._relay = StreamRelay(visualizer)
        self._commands: queue.Queue = queue.Queue()
        self._runner: Optional[DynamicCalibrationRunner] = None
        self._pipeline: Optional[CalibrationPipeline] = None
        self._notice: Optional[dict] = None
        self._pipeline_error: Optional[str] = None
        self._restart_requested = False
        self._state: dict = {}
        self._use_device(device)

    def register_services(self):
        self._visualizer.registerService("Get Calibration State", lambda _: self._state)
        commands = {
            "Check Calibration": self._check,
            "Recalibrate": self._recalibrate,
            "Cancel Calibration": self._cancel,
            "Apply Calibration": self._apply,
            "Flash Calibration": self._flash,
            "Discard Calibration": self._discard,
            "Select Cameras": self._select_cameras,
            "Select Group": self._select_group,
            "Set Camera Poses": self._set_camera_poses,
            "Restore Calibration": self._restore,
        }
        for name, handler in commands.items():
            self._visualizer.registerService(name, self._queue_command(handler))

    def run(self, should_stop: Callable[[], bool]):
        while not should_stop():
            self._restart_requested = False
            try:
                if self._device.isClosed():
                    self._reconnect(should_stop)
                    if should_stop():
                        return
                self._plan = self._create_plan()
                self._publish_state()
                self._run_pipeline(should_stop)
            except (RuntimeError, dai.MessageQueue.QueueException) as error:
                # Reported to the frontend and retried after a delay.
                logger.error("Pipeline failed: %s", error)
                self._pipeline_error = str(error)
                self._relay.detach()
                self._publish_state()
                self._reconnect_for_commands(should_stop)
                self._wait_for_retry(should_stop)
            finally:
                self._relay.detach()
                # Shows the streams as starting while the device reconnects.
                self._publish_state()

    def _reconnect_for_commands(self, should_stop: Callable[[], bool]):
        """Reopen a closed device, since commands such as Restore need one while the pipeline is down."""
        if not self._device.isClosed():
            return
        try:
            self._reconnect(should_stop)
        except RuntimeError as error:
            self._pipeline_error = str(error)
            self._publish_state()

    def _topic_groups(self):
        """Every topic a pipeline of this device can feed, mapped to its panel group."""
        topics = {}
        for socket in self._profile.calibratable_sockets:
            topics[socket.name] = socket.name
            topics[f"{socket.name}{OVERLAY_SUFFIX}"] = socket.name
        if self._profile.stereo_pairs():
            topics[DEPTH_TOPIC] = DEPTH_TOPIC
        return topics

    def _use_device(self, device: dai.Device):
        """Read a newly opened device, which can be another device than before.

        Camera modules can also change while the power is off, so the profile is read again.
        """
        # DepthAI's own reconnect would restart the old pipeline on the new connection.
        device.setMaxReconnectionAttempts(0)
        device_id = device.getDeviceId()
        if device_id != self._device_id:
            if self._device_id is not None:
                logger.info("Another device took over: %s.", device_id)
            self._device_id = device_id
            self._history = CalibrationHistory(self._storage, device_id)
            self._forget_device_state()
        self._device = device
        self._profile = DeviceProfile(device)
        self._writer = CalibrationWriter(device, self._profile)
        self._relay.add_topics(self._topic_groups())

    def _reconnect(self, should_stop: Callable[[], bool]):
        """Open a device again; the previous session can take a few seconds to release it.

        Returns without a device when the app should stop.
        """
        deadline = time.monotonic() + RECONNECT_TIMEOUT_S
        if self._profile.platform == dai.Platform.RVC2:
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

    def _forget_device_state(self):
        """Drop the selection and results of the previous device."""
        self._selection: Optional[list[dai.CameraBoardSocket]] = None
        self._active_group = 0
        self._plan: dict = {}
        self._pending: Optional[dict] = None
        self._result: Optional[dict] = None
        self._failure: Optional[dict] = None
        self._applied = False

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
        if any(
            info.getDeviceId() == self._device_id
            for info in dai.Device.getAllAvailableDevices()
        ):
            return dai.Device(dai.DeviceInfo(self._device_id))
        return dai.Device()

    def _wait_until_rvc2_is_free(
        self, deadline: float, should_stop: Callable[[], bool]
    ):
        """Wait for the closed RVC2 device to reboot into its bootloader.

        Opening it before then takes the crash-dump path: on a PoE device the open
        blocks for about a minute and fails, where waiting reconnects in about 20 s.
        """
        while not should_stop() and time.monotonic() < deadline:
            if any(
                info.getDeviceId() == self._profile.device_id
                and info.state in RVC2_FREE_STATES
                for info in dai.Device.getAllAvailableDevices()
            ):
                return
            time.sleep(0.5)

    def _queue_command(self, handler: Callable[[dict], None]):
        def service(payload):
            self._commands.put((handler, payload or {}))
            return {"ok": True}

        return service

    def _run_pipeline(self, should_stop: Callable[[], bool]):
        group = self._plan["group"]
        full = self._profile.read_calibration()
        self._device.setCalibration(for_group(full, group) if len(group) >= 2 else full)
        try:
            with dai.Pipeline(self._device) as pipeline:
                self._pipeline = CalibrationPipeline(
                    pipeline, self._profile, full, group, self._plan["stereoPair"]
                )
                self._runner = self._create_runner()
                self._relay.attach(
                    {
                        name: output
                        for name, (output, _) in self._pipeline.topics.items()
                    }
                )
                pipeline.start()
                logger.info("Pipeline started.")
                self._pipeline_error = None
                self._publish_state()
                while not should_stop() and not self._restart_requested:
                    if not self._forward_streams(pipeline):
                        self._lose_device()
                    self._process_commands()
                    self._poll_runner()
                    time.sleep(LOOP_INTERVAL_S)
        finally:
            self._runner = None
            self._pipeline = None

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

    def _lose_device(self):
        """Report the lost device and leave the pipeline."""
        if self._runner is not None and self._runner.run is not None:
            self._failure = {
                "code": "failed",
                "message": "The connection to the device was lost during the run.",
                "canForce": False,
            }
        self._runner = None
        # Closing a device that lost power blocks for about a minute, so show
        # the error before leaving the pipeline context.
        self._pipeline_error = CONNECTION_LOST
        self._relay.detach()
        self._publish_state()
        raise RuntimeError(CONNECTION_LOST)

    def _create_runner(self):
        node = self._pipeline.dynamic_calibration
        if node is None:
            return None
        poses_pending = self._history.poses_pending
        return DynamicCalibrationRunner(
            node,
            keep_camera_centers=not poses_pending,
            relaxed_coverage=poses_pending or len(self._plan["group"]) > 2,
            on_coverage=self._pipeline.coverage.update,
        )

    def _wait_for_retry(self, should_stop: Callable[[], bool]):
        deadline = time.monotonic() + PIPELINE_RETRY_S
        while (
            not should_stop()
            and not self._restart_requested
            and time.monotonic() < deadline
        ):
            self._process_commands()
            time.sleep(0.1)

    # Planning

    def _create_plan(self):
        calibration = self._profile.read_calibration()
        with_intrinsics = self._profile.sockets_with_intrinsics(calibration)
        reference, poses = (
            stored_poses(calibration, set(with_intrinsics))
            if self._profile.is_ffc
            else (None, {})
        )
        return {
            **self._plan_groups(calibration, with_intrinsics),
            "poseReference": reference,
            "storedPoses": poses,
            "intrinsics": camera_intrinsics(calibration, with_intrinsics),
        }

    def _plan_groups(
        self,
        calibration: dai.CalibrationHandler,
        with_intrinsics: list[dai.CameraBoardSocket],
    ):
        stereo_pairs = [
            pair
            for pair in self._profile.stereo_pairs()
            if set(pair) <= set(with_intrinsics)
        ]
        unsupported = self._get_unsupported_reason(calibration, with_intrinsics)
        needs_poses = unsupported is None and self._needs_poses(
            calibration, with_intrinsics
        )
        if unsupported or needs_poses:
            return self._empty_plan(with_intrinsics, unsupported, needs_poses)
        planner = OverlapPlanner(
            calibration,
            {
                socket: self._profile.camera(socket).calibration_size
                for socket in with_intrinsics
            },
        )
        if self._selection is None or not set(self._selection) <= set(with_intrinsics):
            self._selection = self._default_selection(
                planner, stereo_pairs, with_intrinsics
            )
        groups = planner.get_groups(self._selection)
        calibration_groups = [group for group in groups if len(group) >= 2]
        self._active_group = min(
            self._active_group, max(len(calibration_groups) - 1, 0)
        )
        group = calibration_groups[self._active_group] if calibration_groups else []
        group_pairs = [pair for pair in stereo_pairs if set(pair) <= set(group)]
        return {
            "camerasWithIntrinsics": with_intrinsics,
            "unsupportedReason": None
            if calibration_groups
            else "The selected cameras do not see a shared part of the scene.",
            "needsPoses": False,
            "groups": calibration_groups,
            "unchanged": [group[0] for group in groups if len(group) == 1],
            "group": group,
            "stereoPair": planner.get_best_stereo_pair(group_pairs)
            if group_pairs
            else None,
        }

    def _get_unsupported_reason(
        self,
        calibration: dai.CalibrationHandler,
        with_intrinsics: list[dai.CameraBoardSocket],
    ):
        if len(self._profile.calibratable_sockets) < 2:
            return "Dynamic Calibration needs at least two color or mono cameras."
        if len(with_intrinsics) < 2:
            return "Fewer than two cameras have intrinsic calibration, which this app cannot create."
        if not self._profile.supports_dynamic_calibration(calibration):
            return (
                "This device's stereo calibration does not support Dynamic Calibration."
            )
        return None

    def _needs_poses(
        self,
        calibration: dai.CalibrationHandler,
        with_intrinsics: list[dai.CameraBoardSocket],
    ):
        """FFC cameras need approximate poses until calibration links them into one rig."""
        if not self._profile.is_ffc:
            return False
        if link_errors(calibration):
            return True
        normalized = reconcile(calibration, set(with_intrinsics)).eepromToJson()
        roots = [
            socket
            for socket, data in normalized["cameraData"]
            if dai.CameraBoardSocket(socket) in with_intrinsics
            and data["extrinsics"]["toCameraSocket"] == dai.CameraBoardSocket.AUTO.value
        ]
        return len(roots) > 1

    def _empty_plan(
        self,
        with_intrinsics: list[dai.CameraBoardSocket],
        unsupported: Optional[str],
        needs_poses: bool,
    ):
        return {
            "camerasWithIntrinsics": with_intrinsics,
            "unsupportedReason": unsupported,
            "needsPoses": needs_poses,
            "groups": [],
            "unchanged": [],
            "group": [],
            "stereoPair": None,
        }

    def _default_selection(
        self,
        planner: OverlapPlanner,
        stereo_pairs: list[tuple[dai.CameraBoardSocket, dai.CameraBoardSocket]],
        with_intrinsics: list[dai.CameraBoardSocket],
    ):
        if stereo_pairs and not self._profile.is_ffc:
            return list(planner.get_best_stereo_pair(stereo_pairs))
        return list(with_intrinsics)

    # Commands

    def _process_commands(self):
        while True:
            try:
                handler, payload = self._commands.get_nowait()
            except queue.Empty:
                return
            try:
                handler(payload)
            except (
                CommandRejected,
                CalibrationWriteFailed,
                InvalidCameraPoses,
                CalibrationGraphError,
                RuntimeError,
            ) as error:
                logger.warning("%s", error)
                self._set_notice("error", str(error))
            except (KeyError, TypeError, ValueError) as error:
                # Malformed service payloads must not stop the app.
                logger.warning("Rejected malformed request %r: %r", payload, error)
                self._set_notice("error", f"The request was not understood: {error!r}")
            self._publish_state()

    def _check(self, payload: dict):
        self._start_run("quality", bool(payload.get("force")))

    def _recalibrate(self, payload: dict):
        self._start_run("recalibration", bool(payload.get("force")))

    def _start_run(self, kind: str, force: bool):
        if self._runner is None:
            raise CommandRejected(
                "Calibration is not available for the selected cameras."
            )
        self._failure = None
        self._result = None
        if not self._applied:
            # An applied calibration stays flashable while the user checks it.
            self._pending = None
        self._runner.start(kind, force)

    def _cancel(self, _: dict):
        if self._runner is not None:
            self._runner.cancel()

    def _apply(self, _: dict):
        merged = self._require_pending()
        self._runner.apply(for_group(merged, self._plan["group"]))
        self._applied = True
        self._set_notice(
            "info", "The new calibration is in use, but not yet saved on the device."
        )

    def _flash(self, _: dict):
        merged = self._require_pending()
        group = self._plan["group"]
        self._history.add(
            f"Before recalibrating {' + '.join(socket.name for socket in group)}",
            self._device.readCalibration().eepromToJson(),
        )
        self._writer.flash(merged.eepromToJson(), CAMERA_FIELDS)
        self._pending = None
        self._applied = False
        last_group = self._active_group >= len(self._plan["groups"]) - 1
        # Entered poses stay approximate until a selection of every camera has been
        # solved; saving one pair must not mark the other cameras as calibrated.
        covers_rig = set(self._selection or []) >= set(
            self._plan["camerasWithIntrinsics"]
        )
        if self._history.poses_pending and last_group and covers_rig:
            self._history.set_poses_pending(False)
        if last_group:
            self._set_notice("success", "Calibration saved on the device.")
        else:
            self._active_group += 1
            self._set_notice(
                "success",
                f"Group {self._active_group} of {len(self._plan['groups'])} saved. Calibrate the next group.",
            )
        self._restart()

    def _discard(self, _: dict):
        self._pending = None
        self._result = None
        if self._applied:
            self._applied = False
            self._restart()

    def _select_cameras(self, payload: dict):
        sockets = [
            dai.CameraBoardSocket.__members__[name] for name in payload["cameras"]
        ]
        if len(sockets) < 2 or not set(sockets) <= set(
            self._plan["camerasWithIntrinsics"]
        ):
            raise CommandRejected(
                "Select at least two cameras with intrinsic calibration."
            )
        self._selection = [
            socket
            for socket in self._plan["camerasWithIntrinsics"]
            if socket in sockets
        ]
        self._active_group = 0
        self._clear_results()
        self._restart()

    def _select_group(self, payload: dict):
        index = int(payload["index"])
        if not 0 <= index < len(self._plan["groups"]):
            raise CommandRejected("That camera group does not exist.")
        self._active_group = index
        self._clear_results()
        self._restart()

    def _set_camera_poses(self, payload: dict):
        root = dai.CameraBoardSocket.__members__[payload["reference"]]
        poses = {
            dai.CameraBoardSocket.__members__[name]: CameraPose.from_request(pose)
            for name, pose in payload["poses"].items()
        }
        calibration = apply_camera_poses(self._profile.read_calibration(), root, poses)
        self._history.add(
            "Before entering camera poses",
            self._device.readCalibration().eepromToJson(),
        )
        self._writer.flash(calibration.eepromToJson(), CAMERA_FIELDS)
        self._history.set_poses_pending(True)
        self._selection = None
        self._active_group = 0
        self._clear_results()
        self._set_notice(
            "success", "Camera poses saved. Run Recalibrate to solve the exact poses."
        )
        self._restart()

    def _restore(self, payload: dict):
        entry_id = payload["id"]
        if entry_id == "factory":
            label, calibration = "factory calibration", self._read_factory_calibration()
        else:
            entry = self._history.find(entry_id)
            if entry is None:
                raise CommandRejected("That calibration is no longer in the history.")
            label, calibration = f"“{entry['label']}”", entry["calibration"]
        if not calibration["cameraData"]:
            raise CommandRejected("That calibration holds no camera data.")
        self._history.add(
            f"Before restoring {label}", self._device.readCalibration().eepromToJson()
        )
        self._writer.flash(calibration, RESTORE_FIELDS)
        self._selection = None
        self._active_group = 0
        self._clear_results()
        self._set_notice("success", f"Restored {label}.")
        self._restart()

    def _read_factory_calibration(self):
        try:
            return self._profile.read_factory_calibration().eepromToJson()
        except RuntimeError as error:
            raise CommandRejected(
                f"The factory calibration could not be read: {error}"
            ) from error

    def _require_pending(self):
        if self._pending is None or self._runner is None:
            raise CommandRejected(
                "There is no new calibration to use. Run Recalibrate first."
            )
        return self._pending["merged"]

    def _clear_results(self):
        self._pending = None
        self._result = None
        self._failure = None
        self._applied = False

    def _restart(self):
        self._restart_requested = True

    # Dynamic Calibration progress

    def _poll_runner(self):
        if self._runner is None or self._runner.run is None:
            return
        outcome = self._runner.poll()
        if isinstance(outcome, RunFailure):
            self._failure = {
                "code": outcome.code,
                "message": outcome.message,
                "canForce": outcome.can_force,
            }
        elif isinstance(outcome, RunResult):
            try:
                self._handle_result(outcome)
            except CalibrationGraphError as error:
                logger.warning("Cannot merge the calibration result: %s", error)
                self._result = None
                self._failure = {
                    "code": "failed",
                    "message": str(error),
                    "canForce": False,
                }
        self._publish_state()

    def _handle_result(self, result: RunResult):
        summary = summarize(result.difference)
        self._result = {"kind": result.kind, **summary}
        if result.kind != "recalibration":
            return
        self._pending = {
            "merged": merge_result(self._profile.read_calibration(), result.calibration)
        }

    def _set_notice(self, kind: str, message: str):
        self._notice = {"id": time.time_ns(), "kind": kind, "message": message}

    # State for the frontend

    def _publish_state(self):
        run = self._runner.run if self._runner is not None else None
        self._state = {
            "device": {
                "id": self._profile.device_id,
                "product": self._profile.product_name,
                "platform": self._profile.platform.name,
                "isFfc": self._profile.is_ffc,
            },
            "cameras": [
                {
                    "socket": camera.socket.name,
                    "sensor": camera.sensor_name,
                    "kind": camera.kind,
                    "hasIntrinsics": camera.socket
                    in self._plan.get("camerasWithIntrinsics", []),
                    "intrinsics": self._plan.get("intrinsics", {}).get(camera.socket),
                }
                for camera in self._profile.cameras
            ],
            "selection": [socket.name for socket in self._selection or []],
            "groups": [
                [socket.name for socket in group]
                for group in self._plan.get("groups", [])
            ],
            "activeGroup": self._active_group,
            "unchanged": [socket.name for socket in self._plan.get("unchanged", [])],
            "streams": self._relay.active,
            "hasDepthPreview": DEPTH_TOPIC in self._relay.active,
            "unsupportedReason": self._plan.get("unsupportedReason"),
            "needsPoses": self._plan.get("needsPoses", False),
            "posesPending": self._history.poses_pending,
            "poseReference": self._plan["poseReference"].name
            if self._plan.get("poseReference")
            else None,
            "storedPoses": {
                socket.name: pose.to_json()
                for socket, pose in self._plan.get("storedPoses", {}).items()
            },
            "run": None
            if run is None
            else {
                "kind": run.kind,
                "phase": run.phase,
                "force": run.force,
                "dataAcquired": run.progress.data_acquired,
                "coverageAcquired": run.progress.coverage_acquired,
            },
            "result": self._result,
            "hasPendingCalibration": self._pending is not None,
            "applied": self._applied,
            "failure": self._failure,
            "notice": self._notice,
            "history": self._history.entries,
            "pipelineError": self._pipeline_error,
        }
