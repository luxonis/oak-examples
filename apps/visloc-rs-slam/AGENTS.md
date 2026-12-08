# AGENTS.md

## Summary

Visual-inertial SLAM on OAK 4 with the visloc-rs Basalt-port estimator, sparse mapper and map localization, fed by the `CAM_B`/`CAM_C` stereo pair and IMU. Three modes: SLAM with a temporary map, SLAM that saves its map (`--map NAME`), and localization against a saved map (`--localize NAME`). Streams the tracked image, features, the raw VIO and map-frame trajectories and landmarks to the DepthAI Visualizer.

## Use This Example When

- You need camera pose tracking (VIO) from a stereo pair plus IMU on an OAK 4 device.
- You want to map a place once and later localize in that map (map-frame poses that do not drift).
- You want to run a native, non-DepthAI estimator next to a DepthAI pipeline and feed it synchronized images and IMU samples.
- You need sparse 3D landmarks and trajectories in the Visualizer.

## Do Not Use This Example When

- You need dense depth, point clouds or occupancy; use a stereo depth example.
- You target RVC2 or a device without an IMU or without the `CAM_B`/`CAM_C` pair.
- You need a validated, safety-rated pose for navigation.

## Quick Facts

- `Category:` `apps/visloc-rs-slam`
- `Shape:` `script+standalone`
- `Primary task:` stereo visual-inertial SLAM: odometry, a saved sparse map, localization against it
- `Entrypoint:` [main.py](main.py)
- `Standalone path:` [oakapp.toml](oakapp.toml)
- `Frontend:` none
- `Runs on:` RVC4 (OAK 4 D and OAK 4 Pro, all lens variants) in peripheral and standalone mode
- `Requires:` `CAM_B`/`CAM_C` mono pair, IMU (camera-to-IMU calibration, or the nominal OAK 4 D / Pro board position), the native estimator built by [native/build.sh](native/build.sh), a still device for the first second
- `Input:` 640x400 `GRAY8` from `CAM_B` and `CAM_C`, raw accelerometer and gyroscope at 200 Hz
- `Output:` `Tracked image`, `Tracked features` (ImgAnnotations), `Trajectories and landmarks` (PointCloudData, millimetres)
- `Models:` none; the estimator is the visloc-rs Rust binary
- `Visualizer / UI:` DepthAI Visualizer via `dai.RemoteConnection`

## Read First

- [README.md](README.md)
- [main.py](main.py)
- [utils/slam_node.py](utils/slam_node.py)
- [utils/visloc_backend.py](utils/visloc_backend.py)
- [native/build.sh](native/build.sh)
- [native/visloc_slam.rs](native/visloc_slam.rs)

## Architecture

- [main.py](main.py) checks that the device has `CAM_B`, `CAM_C` and an IMU, builds two `Camera` outputs (640x400 `GRAY8`, `STRETCH`) and an `IMU` node, and links them into `VislocSlam`. `--map NAME` and `--localize NAME` resolve to `<work dir>/visloc-rs-slam/maps/NAME`; `--localize` with a missing map stops with the list of saved maps.
- `VislocSlam` ([utils/slam_node.py](utils/slam_node.py)) is a `ThreadedHostNode`. It owns the estimator subprocess, pairs frames, publishes the undistorted left image, feature annotations with the status line, and a point cloud with the VIO path (grey), the map-frame path (green) and landmarks (blue).
- [utils/visloc_backend.py](utils/visloc_backend.py) converts the device calibration to the estimator's Basalt-style JSON (pinhole after OpenCV undistortion, passed as double-sphere with `xi = alpha = 0`), pairs stereo frames with IMU intervals, and speaks the pipe protocol.
- [native/visloc_slam.rs](native/visloc_slam.rs) is compiled as an example of the `visloc-rs` crate at the pinned commit, which gives it the Basalt pipeline, `visloc_localization` and the example module `examples/basalt_map/map_files.rs` (map save/load). It runs the VIO on the main thread and, by mode (environment variables set by `NativeEstimator`):
  - default (`OAK4_MAP_PATH`): the online mapper on a worker thread with its bounded SQLite working set;
  - `VISLOC_SAVE_MAP=DIR`: the online mapper fully in memory, saved to `DIR` with `NfrMapper::localization_map` and `map_files::save` when stdin closes (once from the last background solve, then after `finalize`); written to `DIR.partial` and renamed;
  - `VISLOC_LOCALIZE_MAP=DIR`: no mapper; `map_files::load`, a `BinaryLandmarkIndex`, and a worker thread that localizes every 5th cam0 image (every 2nd before the first fix) and feeds `OdomCorrection`.

## Data Flow

- Per frame the host writes one JSON line (`width`, `height`, `cameras`, `timestamp_ns`, `imu` rows `[t, gx, gy, gz, ax, ay, az]`, `initialization_imu` for the first frame) and then both images, and reads one JSON line back.
- The reply holds `pose` (`T_vio_imu`), `map_pose` (`T_map_imu`, when known), `active_state_count`, `features` (cam0 pixels), `observations_per_camera`, `vio_ms`, and by mode:
  - SLAM: `mapper` statistics (`keyframes`, `loop_pairs`, `corrections`, `landmarks`) and `correction_age_s`. `mapper.landmarks` (map points, at most 12,000) is included only when the mapper ingested a new packet; it is empty until the first background optimization.
  - Localization: `localization` (`attempts`, `outcomes` counts, `last_attempt` with inliers, search and latency, `seconds_since_fix`, `metres_since_fix`, `correction_set`) and, in the first reply only, `map_landmarks` (counts and at most 30,000 points).
- SLAM map pose: after each background optimization the adapter takes the newest keyframe the optimizer moved and sets `T_map_vio = T_optimized · T_raw⁻¹` (`optimized_correction`); `map_pose = T_map_vio · pose`. Before the first optimization it is the VIO pose.
- The node publishes `CAM_B` positions, `T_imu_CAM_B` applied to both poses, in the map frame without a further offset.

## Modification Guide

- `Safe to change:` Visualizer colours and topic names, status text, `--fps` and exposure defaults, the map size cap, the localization rate constants at the top of `visloc_slam.rs`.
- `Requires care:` image size (the adapter accepts only 640x400), the 1 ms pairing tolerance, the IMU rate, the tracked-pose heuristic in `tracking_valid`, estimator settings in [native/visloc_config.json](native/visloc_config.json) (a saved map records the mapper's detector budget; localization repeats it), the `OdomCorrection` gates.
- `Likely to break if changed blindly:` the saved-map layout (visloc-rs `map_files`), timestamp handling (exposure midpoint, device clock shared with IMU), the pipe protocol on either side, the calibration conversion and frame conventions, the visloc-rs commit pin.

## Constraints

- The adapter only accepts 640x400 images and the camera count given in the calibration.
- Camera timestamps use the exposure midpoint; IMU and camera share the device clock. Accelerometer samples are interpolated at gyroscope times, never extrapolated; gaps over 50 ms or camera gaps over 2 s stop the node.
- IMU noise and bias random walks are generic values; `cam_time_offset_ns` is 0.
- `StereoImuSynchronizer` estimates gyroscope and accelerometer biases from the first second of IMU data, if the device was still then, and subtracts them. Without this a static OAK 4 Pro's pose ran about 20 km away in 4.5 minutes.
- When the device has no camera-to-IMU calibration, `ensure_imu_extrinsics` (called in [main.py](main.py)) matches the product family (`OAK-4-D-*`, `OAK-4-PRO-*` or the NG9498 board) and sets the nominal LSM6DSV position from the matching luxonis/depthai-boards board file (`OAK-4-D.json`, `OAK-4-D-W.json`, `OAK-4-D-W-97.json`, mapped as in `batch/oak_4_d.json`) in the in-memory calibration only, logging the board. Other products without IMU calibration stop with a clear message.
- The temporary SQLite map is recreated on every start because it is tied to the calibration. It grows with keyframes; `--max-map-mb` stops the app before it fills storage. `--map` holds the whole map in the estimator's memory instead (the SQLite working set evicts old keyframes, which a saved map needs), and `--max-map-mb` then caps the estimator's RSS.
- A saved map holds the calibration it was made with; `--localize` stops when cam0's intrinsics or size differ by more than 1 %.
- The OAK 4 agent kills an app 10 s after the stop request and `NativeEstimator.close` waits 8 s, so the final optimization of a long `--map` session can be cut short; the save from the last background optimization, made before it, remains.
- Upgrading visloc-rs means changing `VISLOC_COMMIT` in [native/build.sh](native/build.sh) and checking that `visloc_slam.rs` still compiles against its API, including `examples/basalt_map/map_files.rs`.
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
- `Validation status:` standalone on an OAK 4 D FF (serial 3183151382, Luxonis OS 1.49.1, static HIL bench), prebuilt aarch64 binary, about 90-100 s per mode, all with `Pipeline started.`, 20 frames/s and a clean stop. SLAM: estimator 1.1 cores / 74 MB, Python 1.35 cores / 478 MB, 848 keyframes, map corrections every 10 s, 0 loop pairs. `VISLOC_MAP=bench`: estimator 1.5 cores / 136 MB at 924 keyframes, map saved on stop (needs the SIGTERM handler in `main.py`). `VISLOC_LOCALIZE=bench`: estimator 0.6 core / 16 MB, Python 0.56 core / 541 MB, 350 attempts and no fix, because that bench's view gave the mapper no landmarks (the map had 1004 keyframes and 0 landmarks; the previous version of this example also showed 0 landmarks and metres of drift on it that day). Offline, a 9 s recording from an OAK 4 D Pro AF saved a 72-keyframe, 47-landmark map, and localizing the same recording against it gave 25 fixes in 30 attempts (P3P 5 ms per attempt on x86). Not validated: localization fixes on hardware, a moving device, loop closure, map-frame accuracy.
