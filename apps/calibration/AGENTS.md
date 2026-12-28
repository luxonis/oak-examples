# AGENTS.md

## Summary

Offline calibration app for stereo, ToF and FFC devices. It checks and recalibrates camera extrinsics with Dynamic Calibration, saves them to the device and restores earlier calibrations.

## Use This Example When

- You need a guided Dynamic Calibration workflow with a custom frontend: check quality, recalibrate, try, save and roll back.
- You need to calibrate more than two cameras, or an FFC rig whose cameras are not yet linked by extrinsics.
- You need a reference for writing calibration to EEPROM safely: board info preserved, readback verified, previous calibration restored on mismatch.
- You need an app that must work with no internet connection.

## Do Not Use This Example When

- You need the minimal keyboard-driven Dynamic Calibration example; use `depth-measurement/dynamic-calibration`.
- You need intrinsic calibration or ToF extrinsics; those need a calibration board and the manual calibration procedure.
- You need continuous background recalibration inside another application.

## Quick Facts

- `Category:` `apps/calibration`
- `Shape:` `frontend`
- `Primary task:` offline Dynamic Calibration, EEPROM flashing and restore
- `Entrypoint:` [backend/src/main.py](backend/src/main.py)
- `Standalone path:` [oakapp.toml](oakapp.toml)
- `Frontend:` [frontend/src/App.tsx](frontend/src/App.tsx)
- `Runs on:` RVC2 peripheral (tested on OAK-D-PRO-POE-AF), RVC4 peripheral and RVC4 standalone (tested on OAK4-D-PRO-AF)
- `Requires:` at least two color or mono cameras with intrinsic calibration on the device
- `Input:` every color and mono camera; full-resolution frames of the active calibration group
- `Output:` an H.264 preview per camera, a coverage overlay per calibrated camera, a `Depth` preview when the group holds a stereo pair, and calibration services
- `Models:` none
- `Visualizer / UI:` custom static frontend

## Read First

- [backend/src/utils/calibration_app.py](backend/src/utils/calibration_app.py): workflow, planning, commands, flashing and the state sent to the frontend
- [backend/src/utils/calibration_pipeline.py](backend/src/utils/calibration_pipeline.py): cameras, DynamicCalibration node, coverage overlay and depth preview
- [backend/src/utils/dynamic_calibration_runner.py](backend/src/utils/dynamic_calibration_runner.py): LoadImage/Calibrate command loop, timeouts and failure codes
- [backend/src/utils/calibration_graph.py](backend/src/utils/calibration_graph.py): scoping a calibration to one group and merging a solved group back
- [backend/src/utils/calibration_writer.py](backend/src/utils/calibration_writer.py): EEPROM writes with readback verification
- [backend/src/utils/camera_poses.py](backend/src/utils/camera_poses.py): approximate FFC camera poses entered by the user
- [backend/src/utils/overlap_planner.py](backend/src/utils/overlap_planner.py): grouping cameras whose views overlap
- [backend/src/utils/stream_relay.py](backend/src/utils/stream_relay.py): topics that outlive pipeline restarts
- [frontend/src/App.tsx](frontend/src/App.tsx) and [frontend/src/CalibrationCard.tsx](frontend/src/CalibrationCard.tsx): UI and state polling
- [frontend/src/sensorView/](frontend/src/sensorView/): 3D sensor view of the FFC camera poses being entered

## Architecture

- The logic is extracted from the Viewer's Dynamic Calibration and FFC calibration flows and keeps their thresholds and EEPROM rules.
- `RemoteConnection(serveFrontend=False)` provides streams and services on port 8765; `depthai_nodes.runtime.serve_frontend` serves `frontend/dist` on port 8082 in peripheral mode.
- Topics are created once for every camera, coverage overlay and the depth preview ([backend/src/utils/stream_relay.py](backend/src/utils/stream_relay.py)). The main loop forwards each pipeline's outputs into them, and `streams` in the state lists the topics the current pipeline feeds.
- Services only queue commands or return a state snapshot. The main loop runs every device call: DynamicCalibration commands, `setCalibration`, `flashCalibration` and pipeline restarts.
- The frontend polls `Get Calibration State` every 500 ms and calls one service per user action.
- The app picks calibration groups when it plans a pipeline. A stereo device starts with its best stereo pair. An FFC device starts with every camera that has intrinsics. The overlap planner splits the selected cameras into groups that share a view, and one group runs at a time.
- Before each pipeline, the device gets a temporary calibration that holds only the group, chained in order to an AUTO root (`calibration_graph.for_group`). The node caches this chain at startup.
- A recalibration result is merged back into the full rig (`merge_result`) before it is applied with `ApplyCalibration` or flashed.
- Flashing copies only `cameraData` into the current USER EEPROM calibration and keeps board info. It verifies the readback and restores the previous calibration on a mismatch. The pipeline then restarts with the new calibration.
- Before every write, the replaced USER calibration is saved to `calibration-history-<device id>.json` in the storage directory (`OAKAGENT_STORAGE_APP` in standalone mode, `data/` otherwise). The frontend offers these and the factory calibration for restore.
- FFC rigs without linking extrinsics show a pose editor. It starts from the poses already stored between cameras with intrinsics (`stored_poses`, sent as `storedPoses` and `poseReference`), so only unlinked cameras need new values. The entered poses are flashed, `posesPending` is stored in the history file, and Dynamic Calibration then runs with `keepCameraCenters=False` and relaxed coverage until the last group is saved.
- While the pose editor is open on an FFC rig, `SensorView` draws the poses being entered in 3D under the streams (the `AppShell` `below` slot). The pose editor and the sensor view share one draft (`usePoseDraft`, held in `App`). Dragging a camera's handles writes its pose relative to its parent camera; selecting a camera in either one selects it in the other. `cameras[].intrinsics` in the state shapes the view cones.
- The scene is adapted from the Viewer's Sensor View (`FfcCalibrationScene`) without the IMU and board parts. It draws in the reference camera's frame with -Y as screen up; the Viewer mirrors X instead, which shows the rig vertically flipped.
- The frontend shows calibration guide links only when it can reach `docs.luxonis.com`.

## Data Flow

- `Camera (group sockets) -> 1280x800-bounded NV12 -> DynamicCalibration.inputs[socket]`
- `Camera (all color/mono) -> preview NV12 -> VideoEncoder H.264 -> StreamRelay -> <socket> topic`
- `encoded previews of the group -> CoverageOverlay host node -> StreamRelay -> <socket> overlay annotations (coverage cells and camera name)`
- `encoded previews outside the group -> CameraLabel host node -> StreamRelay -> <socket> overlay annotations (camera name)`
- `preview NV12 of the stereo pair -> StereoDepth -> ApplyDepthColormap -> StreamRelay -> Depth`
- `frontend action -> service -> command queue -> main loop -> DynamicCalibration / EEPROM`

## Modification Guide

- `Safe to change:` UI text, polling interval, preview sizes, the docs links
- `Requires care:` the quality thresholds in `calibration_quality.py` (they match the Viewer), the coverage timeout, which images survive a failed run
- `Likely to break if changed blindly:` `for_group` and `merge_result`, the order of sockets in a group, the fields copied into EEPROM, and running device calls outside the main loop

## Common Adaptations

- `To calibrate only a fixed stereo pair:` replace `_default_selection` in `calibration_app.py` and hide the camera selection card
- `To flash without the try step:` remove the `Apply Calibration` button; flashing does not depend on it
- `To keep more history:` raise `MAX_ENTRIES` in `calibration_history.py`

## Constraints

- Dynamic Calibration needs at least two color or mono cameras with intrinsics and a textured, static scene that the camera moves across. A run stops after 30 seconds in which neither its data nor its coverage grew (the longest pause in growth seen on an unsynchronized five-camera OAK 4 FFC was 6 seconds), or when its images are complete but cover too little of the image. A fixed 60-second limit was too short for an OAK 4 FFC with five unsynchronized cameras: coverage was full within 40 seconds, but data reached only 16 to 31%. Loaded images are kept for a forced solve; a normal run starts over.
- ToF sensors are not recalibrated; their extrinsics need the board-based manual calibration.
- RVC2 devices need `stereoEnableDistortionCorrection` set and `stereoUseSpecTranslation` unset in EEPROM.
- The frontend needs `@luxonis/depthai-viewer-common` 4.6.0 or later. With 4.2.9 the CAM_B and CAM_C H.264 previews of an OAK-D PoE (RVC2) never displayed, although the backend sent them; 4.6.0 includes the RVC2 H.264 decoder fixes.
- The RVC2 H.264 encoder needs a width that is a multiple of 32 and a height that is a multiple of 8; `device_profile._fit` rounds every stream size that way.
- A closed RVC2 device reboots into its bootloader. Opening it before then takes the crash-dump path, which on PoE blocks for about a minute and fails, so `_reconnect` first waits for the bootloader state. A restart still takes 20–60 s on an OAK-D PoE.
- DepthAI 3.12.2 on RVC2 sometimes crashes the device when a pipeline with `StereoDepth` stops (1 of 6 probe runs, more often with the full app pipeline). The app survives it through `_reconnect`.
- Every color and mono camera streams a preview, as in the Viewer, so the user sees the whole rig. Cameras outside the active group run without calibration data while the temporary group calibration is set, and DepthAI logs a missing intrinsics warning for them.
- DepthAI 3.12 adds an implicit `AutoCalibration` node to every pipeline without a `DynamicCalibration` node, such as while the pose editor is shown. `CalibrationPipeline` sets `AutoCalibrationMode.OFF`: the app owns calibration, and on an unlinked FFC rig the implicit node logs `Calibration must contain a single socketConnection head` and `DynamicCalibration initialization failed with error code 4`.
- Cameras in the active group request a single output, the calibration size, and their preview is scaled down from it with `ImageManip`. On an OAK 4 FFC with five cameras (DepthAI 3.12.2, Luxonis OS 1.51.1), an OV9282 given a second output streamed nothing on either output; alone, or with two other cameras, the same two outputs worked.
- On an OAK 4 FFC, the camera modules' own EEPROMs (`readCBACalibration`) read as empty while a pipeline runs. `DeviceProfile` reads them once when it connects, before any pipeline starts; reading them later dropped cameras known only from their module out of the calibration, and saving poses failed.
- `StereoDepth.setOutputSize` is not supported on RVC4, so the depth preview uses the preview frames.
- When the device is lost mid-run, DepthAI closes the output queues, and `tryGetAll` raises `dai.MessageQueue.QueueException`, which is not caught as a `RuntimeError`. Before this was handled, the app exited with "MessageQueue was closed" when an OAK 4 FFC dropped off the network. The app now treats a closed queue or a stopped pipeline as a lost device, shows the error first (closing a device that lost power blocks for about a minute), and reconnects. It turns off DepthAI's own reconnect, which would restart the old pipeline. With `--device`, it reopens that address and accepts whichever device answers. Without it, it reopens the previous device while `getAllAvailableDevices` lists it, else the first device found, so the user can swap in another OAK device without restarting the app. A new device gets its own history file, and the selection, groups and results of the previous device are dropped.
- Stopping a pipeline closes its `dai.Device` (verified on DepthAI 3.12.2 with RVC4), so every pipeline restart opens a new connection to the same device. Do not reuse a `dai.Device` across pipelines.
- Adding and removing RemoteConnection topics on every restart while a browser was subscribed stalled the WebSocket server after a few restarts (DepthAI 3.12.2, Windows host). Keep topics stable and forward messages through `StreamRelay`; the app also does not call `registerPipeline`.
- Every state poll (500 ms) parses into new objects. Values passed to the sensor view go through `useStable` in `App`; without it the scene rebuilt twice a second and dropped every drag before it ended.
- `StreamRelay` source queues must stay blocking. A full non-blocking queue frees its oldest message inside the queue lock, and freeing a message made by a Python host node (`CoverageOverlay`, `ApplyDepthColormap`) needs the GIL that the main thread holds in `tryGetAll`. That deadlocked the app and every service call timed out.
- `StreamRelay` must pause after each camera and depth frame (`SEND_INTERVAL_S`). `RemoteConnection` keeps at most three unsent messages per browser and drops the rest; without the pause, an OAK4-D lost up to 10% of its depth frames and some camera frames.

## Non-Obvious Repo Conventions

- Stream panels group each `<socket> overlay` annotation topic with its `<socket>` image topic through `topicGroups`; without it every panel would show every overlay. The `Streams` viewer has no panel titles with `hideToolbar`, so the overlay draws the camera's name.
- `Pipeline started.` is logged after each pipeline start, including restarts after a flash or a group change.
- A pipeline start failure, such as an unsynced external frame sync, is reported in the UI and retried every few seconds instead of exiting. There is no retry button: the app retries on its own, and a click queued while it reconnected restarted the pipeline that had just started.

## Related Examples

- [depth-measurement/dynamic-calibration](https://github.com/luxonis/oak-examples/tree/main/depth-measurement/dynamic-calibration): minimal keyboard-driven Dynamic Calibration with an annotation HUD
- [depth-measurement/auto-calibration](https://github.com/luxonis/oak-examples/tree/main/depth-measurement/auto-calibration): automatic calibration checks inside a running pipeline
- [custom-frontend/raw-stream](https://github.com/luxonis/oak-examples/tree/main/custom-frontend/raw-stream): the minimal custom frontend this app's shell comes from

## Validation

- `Hardware check:` run a check on a stereo device, recalibrate, try the result, save it, check again, then restore the calibration from before recalibrating.
- `Run:` standalone: `oakctl app run .`; peripheral: install backend requirements, build `frontend` with `npm ci && npm run build`, then run `python backend/src/main.py --device <DEVICE>`.
- `Success looks like:` previews of every camera, green coverage cells that grow while the camera moves, a quality verdict, and a saved calibration that survives a restart.
- `Common failure meaning:` "camera is not running" means the device could not start its cameras or the connection to it was lost; a timeout means the scene lacks texture or the camera did not move; a rejected result means the solved poses moved too far and the scene should change.
