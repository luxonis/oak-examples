# AGENTS.md

## Summary

This is the reference for guided on-device IMU calibration: six static poses give the accelerometer scale and bias and the gyroscope bias; a recording of an AprilGrid or a depthai ChArUco board while the device moves gives the IMU -> camera rotation, translation and time shift (a Python port of the Kalibr-style spline calibration of Luxonis Dynamic Calibration). It previews the result on live data, then flashes it after user confirmation.

## Use This Example When

- You need to recalibrate or fix the IMU extrinsics or the accelerometer/gyroscope calibration stored in EEPROM, including devices whose camera sits at an angle in the enclosure or whose IMU is on another board.
- You want a custom frontend that plots live IMU data, shows a camera, and drives a backend state machine through services, in both peripheral and standalone modes.
- You need to read or write IMU calibration through `CalibrationHandler`.

## Do Not Use This Example When

- You only need to read IMU data; start from a simpler IMU example instead.
- You need camera intrinsics/extrinsics or stereo calibration; the camera intrinsics must already be in EEPROM.

## Quick Facts

- `Category:` `apps/imu-calibration`
- `Shape:` `frontend`
- `Primary task:` IMU calibration (poses + target recording) and EEPROM flashing
- `Entrypoint:` [main.py](main.py)
- `Standalone path:` [oakapp.toml](oakapp.toml)
- `Frontend:` [frontend/src/App.tsx](frontend/src/App.tsx)
- `Runs on:` RVC2 peripheral, RVC4 peripheral, and RVC4 standalone packaging
- `Requires:` a device with an IMU and camera intrinsics in EEPROM; a monitor to show the target; Node.js 22+ and a built frontend (`npm ci && npm run build`) for peripheral mode; network access to GitHub for the depthai-boards lookup (optional)
- `Input:` `ACCELEROMETER_RAW` and `GYROSCOPE_RAW` at 200 Hz; the calibration camera (fixed-focus `CAM_B`/`CAM_C` by default, else board design or `--camera`, with manual focus locked to the calibrated lens position on autofocus cameras) as GRAY8 at 20 fps, width \<= 1280, and as H.264 for the viewer
- `Output:` `Camera` topic (H.264), `IMU State` / `IMU Action` services, JSON reports, `.npz` recordings and EEPROM backups in `--output-dir`, flashed calibration
- `Models:` none
- `Visualizer / UI:` custom React frontend using `@luxonis/depthai-viewer-common`; served by `depthai_nodes.runtime.serve_frontend` on port 8082 in peripheral mode and by the OAK agent in standalone mode; displays the chosen calibration target inline in the main area during the target step

## Read First

- [main.py](main.py): frontend hosting, device connection, mounting lookup, camera + IMU pipeline, service registration
- [utils/calibrator_node.py](utils/calibrator_node.py): steps (poses, target recording, results), `state()` / `action()` service handlers, solve thread, report and flash
- [utils/camera_imu.py](utils/camera_imu.py): camera-IMU spline calibration (Levenberg-Marquardt on the target corners and IMU samples)
- [utils/aprilgrid.py](utils/aprilgrid.py): AprilGrid layout, printable image, detection and pose
- [utils/charuco.py](utils/charuco.py): the depthai `calibrate.py` ChArUco boards, their images in `frontend/public/targets/`, detection
- [utils/calibration.py](utils/calibration.py): poses, gravity-magnitude fit, `[Q|b]` for a given rotation, sanity checks
- [utils/device_info.py](utils/device_info.py): calibration camera setup, device and stored-calibration summary, stored camera and IMU poses for the 3D view
- [utils/board_config.py](utils/board_config.py): depthai-boards lookup and EEPROM fallback
- [frontend/src/App.tsx](frontend/src/App.tsx): polling, sample buffer, layout per step, stored vs new curves
- [frontend/src/panels.tsx](frontend/src/panels.tsx): step badges, pose, target recording, results, live check, and device cards
- [frontend/src/RigView.tsx](frontend/src/RigView.tsx): 3D view of the stored camera and IMU frames and the new IMU frame (canvas)
- [frontend/src/api.ts](frontend/src/api.ts): service types, `applyCalibration`

## Architecture

- `IMU` streams RAW samples into the `ImuCalibrator` threaded host node; the calibration camera feeds it GRAY8 frames (non-blocking input) and goes through a `VideoEncoder` (H.264) to the `Camera` topic.
- The frontend polls `IMU State` every 100 ms with `{since}` and gets the step, pose status, recording status, device info, result, and RAW samples newer than `since` (25 Hz, 10 s buffer).
- Buttons call `IMU Action` with `capture`, `back`, `start` / `calibrate` (with `tagCm`), `stop`, `record`, `redo`, `flash`, or `target` (with `target`, one of `state.motion.targets`; only before a recording).
- The steps follow the state: `poses` until six poses give a sane fit, then `motion`, then `results` once a recording is solved.
- During `motion` every frame is searched for the chosen target with unit tag or square size; `cornersSeen` counts the corners found; while recording, detections and RAW IMU samples are kept with device timestamps (exposure middle for frames). Recording stops automatically after 64 s (or on `stop`) and starts `camera_imu.calibrate` in a thread, on the accelerometer corrected with the pose fit and the detections scaled to the tag size.
- `calibrate` follows Dynamic Calibration: time shift from the correlation of rotation speeds, rotation and gyroscope bias from the rotation rates (Kabsch), gravity from the mean force, then Levenberg-Marquardt over the body-pose spline (100 knots/s) with gravity, IMU -> camera pose, time shift and constant biases as border unknowns, eliminated with a Schur complement around a banded solve.
- The flashed values are `R` and `t` from the recording, `Q = R diag(scale) R^T`, `b = -R (scale * offset)`, and gyro bias `-R @ mean(raw_gyro)` from the poses.
- The frontend applies the stored calibration and the new result to the same RAW samples with `applyCalibration`, so stored vs new comparison never changes device state.
- `ImuCalibrator._flash()` backs up the EEPROM JSON, calls `setAccelerometerCalibration`, `setGyroscopeCalibration`, `setImuExtrinsics` (measured translation, design translation as `specTranslation` when there is one), and `flashCalibration`, then re-reads device info. Device info includes `rig`: each camera's `getCameraExtrinsics(socket, recording camera)` and `getImuToCameraExtrinsics(recording camera)` from the stored calibration (cm), so the 3D view shows what is in EEPROM and moves the IMU after a flash.

## Constraints

- DepthAI applies `calibrated = Q @ (R @ raw) + b` (plus sign); RAW streams are sensor-native since DepthAI 3.6. Fitting on non-RAW streams would bake the current extrinsics into the result.
- Do not take `R` from the poses again: they line the camera up with gravity only in a flat, square enclosure. The pose fit uses gravity magnitudes only, so pose order and mirroring do not matter to it.
- Do not enable the magnetometer: IMU packets come at the rate of the slowest enabled sensor, so it decimated the accelerometer and gyroscope (and at 200 Hz it stopped all IMU data on RVC4).
- The target is Kalibr's 6x6 AprilGrid (36h11, two-cell border, tag 0 bottom left, gap 0.3 tag sizes). OpenCV's 36h11 bits are turned by half a turn against the printed tags, hence `_OPENCV_TO_GRID_CORNER`. Targets printed by Kalibr or shown by the Full System Calibration app work too.
- The ChArUco boards are the ones in depthai `charuco_boards_user_calib/` plus the printed 11x8 default (DICT_4X4_1000, marker 0.75 squares). They use OpenCV's legacy layout: with the new layout, boards with an even row count give no corners.
- Corners are refined from where the first pose puts them (`cornerSubPix`, 4 px window); without that the target error was 0.33 px instead of 0.20 px on simulated images.
- Camera intrinsics come from EEPROM for the GRAY8 size, a power-of-two division of the sensor size, so the field of view is the calibrated one.
- `setImuExtrinsics` rejects reflections; the Kabsch start and the updates keep det = +1.
- Do not go back to fitting exact pose targets (`targets = Q @ raw + b`): a few degrees of hand tilt then biases the fit. A real capture gave |g| = 9.98 face down and 9.62 face up that way.
- Service callbacks run on the RemoteConnection thread and the solve in its own thread; all node state is guarded by one lock. Detection runs outside it.
- Raw NV12 preview frames delayed IMU packets by about 2 s on RVC4 peripheral; the viewer stream stays H.264. The GRAY8 frames only feed the detector, which drops frames it cannot keep up with.
- RVC4 reports the IMU as `accel`, so only there board sensor matching uses the first listed sensor (the accel/gyro chip); any other unlisted IMU falls back to the EEPROM mounting.
- The frontend connects to the websocket on port 8765 of the page host; only one instance can run per host.

## Related Examples

- [custom-frontend/raw-stream](https://github.com/luxonis/oak-examples/tree/main/custom-frontend/raw-stream): minimal custom frontend with services
- [apps/p2p-measurement](https://github.com/luxonis/oak-examples/tree/main/apps/p2p-measurement): frontend polling services at a high rate
- [depth-measurement/dynamic-calibration](https://github.com/luxonis/oak-examples/tree/main/depth-measurement/dynamic-calibration): stereo recalibration with flashing

## Validation

- `Run:` `cd frontend && npm ci && npm run build`, then `python3 main.py` (peripheral) or `oakctl app run .` (RVC4 standalone)
- `Math self-checks:` `python3 -m utils.calibration` (poses of a camera mounted at an angle, with hand tilt) and `python3 -m utils.camera_imu` (simulated 25 s recording with a tilted IMU, time shift and biases; recovers the rotation to \< 0.05 deg, translation \< 2 mm, time shift \< 0.5 ms in about 5 s), `python3 -m utils.aprilgrid` (the shipped target image matches `render()`, and a warped grid is found with the right pose), `python3 -m utils.charuco` (shipped board images match `render()`, `--write` regenerates them; warped boards are found with the right pose); `python3 -m utils.camera_imu <recording.npz> <tag cm>` solves a saved recording again
- `Success looks like:` the page shows the pose photo, moving IMU charts, and a filled device panel; captures advance through six poses; the target card says "Target in view"; after Stop the result shows a target error well below 1 px and a plausible IMU position; with the device still, the new `|g|` is about 9.81 m/s² at any orientation and the new gyro means are about 0
- `Common failure meaning:` "Waiting for IMU data" for more than 10 s means the IMU is not streaming; "Wrong orientation" means the pose repeats an earlier one; "too few images" means the target was not in view; a large target error usually means a wrong tag size (fix it and press Calibrate again) or a window resized after measuring
