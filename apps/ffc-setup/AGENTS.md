# AGENTS.md

## Summary

Offline setup app for OAK FFC devices. It shows which camera module sits in which port and streams a labeled preview of every camera, so the user can check the modules and how they are mounted.

## Use This Example When

- You need to check which camera modules an FFC board detects and which port each one is connected to.
- You need a labeled live preview of every camera of a device in one custom frontend.
- You need a reference for reading camera module information (`isCBAEepromAvailable`, `readCBACalibration`) and camera features.
- You need an app that must work with no internet connection.

## Do Not Use This Example When

- You need to stream cameras into the default visualizer without a custom frontend; use `tutorials/camera-demo`.
- You need to calibrate an FFC rig; use `apps/calibration`.
- You need synchronized frames from several cameras for processing; this app streams independent previews.

## Quick Facts

- `Category:` `apps/ffc-setup`
- `Shape:` `frontend`
- `Primary task:` camera port detection and labeled previews of every camera
- `Entrypoint:` [backend/src/main.py](backend/src/main.py)
- `Standalone path:` [oakapp.toml](oakapp.toml)
- `Frontend:` [frontend/src/App.tsx](frontend/src/App.tsx)
- `Runs on:` RVC4 peripheral and RVC4 standalone (tested on OAK-4-FFC with IMX586 and OV9282 modules); RVC2 not tested yet
- `Requires:` any OAK device; empty ports are listed only for boards in `BOARD_PORTS`
- `Input:` every connected color and mono camera
- `Output:` an H.264 preview and a label annotation topic per camera, and the `Get Setup State` and `Retry Pipeline` services
- `Models:` none
- `Visualizer / UI:` custom static frontend

## Read First

- [backend/src/utils/camera_ports.py](backend/src/utils/camera_ports.py): camera detection, module names, known board ports and preview sizes
- [backend/src/utils/ffc_setup_app.py](backend/src/utils/ffc_setup_app.py): main loop, retries, reconnects and the state sent to the frontend
- [backend/src/utils/setup_pipeline.py](backend/src/utils/setup_pipeline.py): camera, encoder and label nodes per camera
- [backend/src/utils/port_label.py](backend/src/utils/port_label.py): host node that draws the port label over each stream
- [frontend/src/App.tsx](frontend/src/App.tsx) and [frontend/src/PortList.tsx](frontend/src/PortList.tsx): UI and state polling

## Architecture

- `RemoteConnection(serveFrontend=False)` provides streams and services on port 8765; `depthai_nodes.runtime.serve_frontend` serves `frontend/dist` on port 8082 in peripheral mode.
- The cameras are detected with `getConnectedCameraFeatures` every time the app opens the device, because modules can be moved while the board's power is off and the host app keeps running. DepthAI's automatic reconnect is turned off (`setMaxReconnectionAttempts(0)`): it would restart the old pipeline without detecting the cameras again.
- The module name comes from the module's own EEPROM (`readCBACalibration(socket).getEepromData().productName`, such as `OAK-FFC-V2-IMX586-FF`). A module without its own EEPROM returns the device's calibration, recognized by the device's board name, and is shown without a module name.
- DepthAI reports only connected cameras. `BOARD_PORTS` lists the ports of known boards so the frontend can show the empty ones.
- Each camera and label topic is created once, when its port first holds a camera, and is never removed ([backend/src/utils/stream_relay.py](backend/src/utils/stream_relay.py)); the main loop forwards each pipeline's outputs into them.
- The app starts without a device. Until it opens one, the state has `device: null` and the frontend shows "Waiting for a device" with the `--device` address. It tries to open the device every 2 seconds after each search (a search for a missing address takes about 12 seconds), so the app can be started before the device is plugged in or booted.
- A pipeline that fails to start is reported in `pipelineError` and retried after 5 seconds or when the frontend calls `Retry Pipeline`. Every retry opens a new device connection. With `--device`, it opens that address and accepts whichever device answers there. Without it, it reopens the previous device while that device is still listed by `getAllAvailableDevices`, and otherwise the first device found, so the user can swap in another OAK device without restarting the app. Every connection reads the device's name, platform and cameras again, and the frontend shows them.
- A swap away from an RVC2 device waits up to 60 seconds for the old device to reach its bootloader (`_wait_until_rvc2_is_free`) before it opens the new one.
- The frontend polls `Get Setup State` every second.

## Data Flow

- `Camera (each color/mono socket) -> preview NV12 (fits 800x600) -> VideoEncoder H.264 -> StreamRelay -> <socket> topic`
- `encoded preview -> PortLabel host node -> StreamRelay -> <socket> label annotations`
- `getConnectedCameraFeatures + module EEPROMs -> Get Setup State -> port list in the frontend`

## Modification Guide

- `Safe to change:` UI text, polling interval, `PREVIEW_SIZE_LIMIT`, `PREVIEW_FPS`, the label style in `port_label.py`
- `Requires care:` `BOARD_PORTS` (a wrong entry lists ports the board does not have), the preview frame rate range in `_to_camera`
- `Likely to break if changed blindly:` creating topics per pipeline instead of through `StreamRelay`, reusing a `dai.Device` after its pipeline stopped

## Common Adaptations

- `To list the empty ports of another board:` add its product name and socket names to `BOARD_PORTS` in `camera_ports.py`
- `To stream at a higher resolution:` raise `PREVIEW_SIZE_LIMIT`; keep the width a multiple of 32 and the height a multiple of 8 for RVC2
- `To stream ToF or thermal sensors:` add their nodes in `setup_pipeline.py` and their kinds to `STREAMABLE_KINDS`

## Constraints

- DepthAI adds an implicit `AutoCalibration` node to every device pipeline and recalibrates the stereo cameras at each start (`ON_START`). `SetupPipeline` sets `AutoCalibrationMode.OFF`, because a setup app must not change calibration. Without it, an FFC rig whose new modules lack extrinsics logs `DynamicCalibration initialization failed with error code 4`.
- ToF and thermal sensors are listed but not streamed. No ToF or thermal module is available for OAK 4 FFC yet.
- The five OAK 4 FFC ports are CAM_A to CAM_E (`BOARD_PORTS`). Detected on hardware: CAM_A on CSI_4, CAM_B on CSI_3, CAM_C on CSI_2, CAM_D on CSI_5 and CAM_E on CSI_0.
- An OV9282 module without its own EEPROM reports `isCBAEepromAvailable` as true, and `readCBACalibration` returns the device's calibration for it.
- The preview frame rate is clamped to the range every sensor mode supports, because the camera picks its sensor mode from the requested preview size.
- The RVC2 H.264 encoder needs a width that is a multiple of 32 and a height that is a multiple of 8; `camera_ports._fit` rounds every preview size that way.
- Stopping a pipeline closes its `dai.Device`, so every retry opens a new connection. A closed RVC2 device must reboot into its bootloader first, so `_reconnect` waits for that state.
- `StreamRelay` source queues must stay blocking. A full non-blocking queue frees its oldest message inside the queue lock, and freeing a message made by a Python host node (`PortLabel`) needs the GIL that the main thread holds in `tryGetAll`.
- `StreamRelay` must pause after each video frame (`SEND_INTERVAL_S`). `RemoteConnection` keeps at most three unsent messages per browser and drops the rest; without the pause, four cameras lost up to 40% of the last camera's frames and its video broke up.
- `HostNode` already defines a read-only `out` property, so `PortLabel` names its output `labels`.

## Non-Obvious Repo Conventions

- Stream panels group each `<socket> label` annotation topic with its `<socket>` image topic through `topicGroups`; without it every panel would show every label.
- The frontend sorts stream panels by topic name, so they follow the port order instead of the order in which the first frames arrive.
- `Pipeline started.` is logged after each pipeline start, including retries.

## Related Examples

- [tutorials/camera-demo](https://github.com/luxonis/oak-examples/tree/main/tutorials/camera-demo): streams every camera to the default visualizer without a custom frontend
- [custom-frontend/raw-stream](https://github.com/luxonis/oak-examples/tree/main/custom-frontend/raw-stream): the minimal custom frontend this app's shell comes from

## Validation

- `Hardware check:` connect modules to some ports of an OAK 4 FFC, start the app and check that each module is listed under the right port, that empty ports show as empty, and that covering a lens darkens the video with that port's label.
- `Run:` standalone: `oakctl app run .`; peripheral: install backend requirements, build `frontend` with `npm ci && npm run build`, then run `python backend/src/main.py --device <DEVICE>`.
- `Success looks like:` a labeled preview of every color and mono camera and a port list that matches the connected modules.
- `Common failure meaning:` "The cameras are not streaming" shows why: the device could not start a camera or encoder, or the app cannot reach the device; a port shown as empty although a module is connected means the device did not detect it, often a loose or reversed FFC cable.
