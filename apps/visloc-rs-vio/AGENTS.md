# AGENTS.md

## Summary

Visual-inertial odometry on OAK 4 with the visloc-rs Basalt-port estimator and sparse mapper, fed by the `CAM_B`/`CAM_C` stereo pair and IMU. Streams the tracked image, features, trajectory and sparse landmarks to the DepthAI Visualizer.

## Use This Example When

- You need camera pose tracking (VIO) from a stereo pair plus IMU on an OAK 4 device.
- You want to run a native, non-DepthAI estimator next to a DepthAI pipeline and feed it synchronized images and IMU samples.
- You need sparse 3D landmarks and a trajectory in the Visualizer.

## Do Not Use This Example When

- You need dense depth, point clouds or occupancy; use a stereo depth example.
- You target RVC2 or a device without an IMU or without the `CAM_B`/`CAM_C` pair.
- You need a validated, safety-rated pose for navigation.

## Quick Facts

- `Category:` `apps/visloc-rs-vio`
- `Shape:` `script+standalone`
- `Primary task:` stereo visual-inertial odometry with a sparse mapper
- `Entrypoint:` [main.py](main.py)
- `Standalone path:` [oakapp.toml](oakapp.toml)
- `Frontend:` none
- `Runs on:` RVC4 (OAK 4 D and OAK 4 Pro, all lens variants) in peripheral and standalone mode
- `Requires:` `CAM_B`/`CAM_C` mono pair, IMU (camera-to-IMU calibration, or the nominal OAK 4 D / Pro board position), the native estimator built by [native/build.sh](native/build.sh), a still device for the first second
- `Input:` 640x400 `GRAY8` from `CAM_B` and `CAM_C`, raw accelerometer and gyroscope at 200 Hz
- `Output:` `Tracked image`, `Tracked features` (ImgAnnotations), `Trajectory and landmarks` (PointCloudData, millimetres)
- `Models:` none; the estimator is the visloc-rs Rust binary
- `Visualizer / UI:` DepthAI Visualizer via `dai.RemoteConnection`

## Read First

- [README.md](README.md)
- [main.py](main.py)
- [utils/vio_node.py](utils/vio_node.py)
- [utils/visloc_backend.py](utils/visloc_backend.py)
- [native/build.sh](native/build.sh)
- [native/visloc_vio.rs](native/visloc_vio.rs)

## Architecture

- [main.py](main.py) checks that the device has `CAM_B`, `CAM_C` and an IMU, builds two `Camera` outputs (640x400 `GRAY8`, `STRETCH`) and an `IMU` node, and links them into `VislocVio`.
- `VislocVio` ([utils/vio_node.py](utils/vio_node.py)) is a `ThreadedHostNode`. It owns the estimator subprocess, pairs frames, publishes the undistorted left image, feature annotations and a point cloud with the trajectory and landmarks.
- [utils/visloc_backend.py](utils/visloc_backend.py) converts the device calibration to the estimator's Basalt-style JSON (pinhole after OpenCV undistortion, passed as double-sphere with `xi = alpha = 0`), pairs stereo frames with IMU intervals, and speaks the pipe protocol.
- [native/visloc_vio.rs](native/visloc_vio.rs) is compiled as a `visloc-basalt` example of the pinned visloc-rs commit. It runs the VIO estimator on the main thread and the online mapper on a worker thread with SQLite persistence.

## Data Flow

- Per frame the host writes one JSON line (`width`, `height`, `cameras`, `timestamp_ns`, `imu` rows `[t, gx, gy, gz, ax, ay, az]`, `initialization_imu` for the first frame) and then both images, and reads one JSON line back.
- The reply holds `pose` (`T_world_imu`), `active_state_count`, `features` (cam0 pixels), `observations_per_camera`, `vio_ms` and `mapper` statistics. `mapper.landmarks` (world points, at most 12,000) is included only when the mapper ingested a new packet; it is empty until the first background optimization.
- The node publishes `T_world_cam = T_world_imu @ T_imu_CAM_B` relative to the first tracked pose.

## Modification Guide

- `Safe to change:` Visualizer colours and topic names, status text, `--fps` and exposure defaults, the map size cap.
- `Requires care:` image size (the adapter accepts only 640x400), the 1 ms pairing tolerance, the IMU rate, the tracked-pose heuristic in `tracking_valid`, estimator settings in [native/visloc_config.json](native/visloc_config.json).
- `Likely to break if changed blindly:` timestamp handling (exposure midpoint, device clock shared with IMU), the pipe protocol on either side, the calibration conversion and frame conventions, the visloc-rs commit pin.

## Constraints

- The adapter only accepts 640x400 images and the camera count given in the calibration.
- Camera timestamps use the exposure midpoint; IMU and camera share the device clock. Accelerometer samples are interpolated at gyroscope times, never extrapolated; gaps over 50 ms or camera gaps over 2 s stop the node.
- IMU noise and bias random walks are generic values; `cam_time_offset_ns` is 0.
- `StereoImuSynchronizer` estimates gyroscope and accelerometer biases from the first second of IMU data, if the device was still then, and subtracts them. Without this a static OAK 4 Pro's pose ran about 20 km away in 4.5 minutes.
- When the device has no camera-to-IMU calibration, `ensure_imu_extrinsics` (called in [main.py](main.py)) matches the product family (`OAK-4-D-*`, `OAK-4-PRO-*` or the NG9498 board) and sets the nominal LSM6DSV position from the matching luxonis/depthai-boards board file (`OAK-4-D.json`, `OAK-4-D-W.json`, `OAK-4-D-W-97.json`, mapped as in `batch/oak_4_d.json`) in the in-memory calibration only, logging the board. Other products without IMU calibration stop with a clear message.
- The SQLite map is recreated on every start because it is tied to the calibration. It grows with keyframes; `--max-map-mb` stops the app before it fills storage.
- Upgrading visloc-rs means changing `VISLOC_COMMIT` in [native/build.sh](native/build.sh) and checking that `visloc_vio.rs` still compiles against its API.
- The adapter is MIT OR Apache-2.0; keep [native/LICENSE-MIT](native/LICENSE-MIT) and [native/LICENSE-APACHE](native/LICENSE-APACHE) with it.

## Non-Obvious Repo Conventions

- The OAK 4 app package drops the executable bit of files under `/app`; [main.py](main.py) copies a non-executable estimator to a temporary directory and marks it executable there.
- `native/bin/` is git-ignored. A prebuilt aarch64 binary there is packaged into the standalone app and skips compiling on the device; a binary for another architecture is rebuilt.
- Topics fed by host-created messages are removed explicitly on shutdown.

## Related Examples

- [depth-measurement/measurement-3d/rgbd-pointcloud](https://github.com/luxonis/oak-examples/tree/main/depth-measurement/measurement-3d/rgbd-pointcloud): dense point clouds from stereo depth instead of sparse landmarks.
- [neural-networks/feature-detection/xfeat](https://github.com/luxonis/oak-examples/tree/main/neural-networks/feature-detection/xfeat): learned feature matching on the same stereo pair, without pose estimation.

## Validation

- `Run:` `bash native/build.sh && python3 main.py` (peripheral) or `oakctl app run .` (standalone).
- `Success looks like:` `Pipeline started.`, then `Tracking.` and a log line every 10 s with frames/s, tracked poses, landmarks, VIO time and map size. Moving the camera moves the green trajectory; landmarks appear after about 100 keyframes.
- `Common failure meaning:` `estimator not found` means `native/build.sh` was not run; `knows nominal IMU positions only for OAK 4 D and OAK 4 Pro` means another device lacks IMU extrinsics; `The device moved during the first second` means the IMU biases were not estimated; `IMU history does not cover` or `IMU gap` means IMU samples are missing; `The estimator exited` points to `visloc-native.log` in the work directory.
- `Validation status:` ran standalone for about 5 minutes on an OAK 4 Pro AF (Luxonis OS 1.49.1, static device, dark and low-texture view): 20 frames/s, VIO 6-15 ms per frame, estimator process about 0.8 core and 98 MB, Python process about 0.45 core and 423 MB, clean stop. A second 2-minute run with the prebuilt aarch64 binary stayed within 0.15 m of the origin; the 5-minute run drifted to about 23 m after 4 minutes and 103 m at the end on the same view. Pose accuracy is not validated; no moving or ground-truth test yet.
