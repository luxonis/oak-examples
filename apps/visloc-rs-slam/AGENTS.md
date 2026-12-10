# AGENTS.md

## Summary

Visual-inertial SLAM on OAK 4 with the visloc-rs Basalt-port estimator, sparse mapper and map localization, fed by the `CAM_B`/`CAM_C` stereo pair and IMU. Two modes: mapping, where the map can be saved at any time from the frontend (or on stop with `--map NAME`), and localization against a saved map (`--localize NAME` or **Load and localize**). A React frontend shows the tracked image, features, the raw VIO and map-frame trajectories and landmarks, and saves, lists, loads and deletes maps; switching mode restarts the pipeline in-process.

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
- `Shape:` `frontend`
- `Primary task:` stereo visual-inertial SLAM: odometry, a saved sparse map, localization against it
- `Entrypoint:` [main.py](main.py)
- `Standalone path:` [oakapp.toml](oakapp.toml)
- `Frontend:` [frontend/](frontend) (React, `@luxonis/depthai-viewer-common`), served by `depthai_nodes.runtime.serve_frontend` on 8082 in peripheral mode and by the OAK agent (`static_frontend`) in standalone mode
- `Runs on:` RVC4 (OAK 4 D and OAK 4 Pro, all lens variants) in peripheral and standalone mode
- `Requires:` `CAM_B`/`CAM_C` mono pair, IMU (camera-to-IMU calibration, or the nominal OAK 4 D / Pro board position), the native estimator built by [native/build.sh](native/build.sh), a still device for the first second
- `Input:` 640x400 `GRAY8` from `CAM_B` and `CAM_C`, raw accelerometer and gyroscope at 200 Hz
- `Output:` `Tracked image`, `Tracked features` (ImgAnnotations), `Trajectories and landmarks` (PointCloudData, millimetres)
- `Models:` none; the estimator is the visloc-rs Rust binary
- `Visualizer / UI:` app frontend via `dai.RemoteConnection` topics and services

## Read First

- [README.md](README.md)
- [main.py](main.py)
- [utils/maps.py](utils/maps.py)
- [frontend/src/App.tsx](frontend/src/App.tsx), [frontend/src/MapControls.tsx](frontend/src/MapControls.tsx)
- [utils/slam_node.py](utils/slam_node.py)
- [utils/visloc_backend.py](utils/visloc_backend.py)
- [native/build.sh](native/build.sh)
- [native/visloc_slam.rs](native/visloc_slam.rs)

## Architecture

- [main.py](main.py) checks that the device has `CAM_B`, `CAM_C` and an IMU, builds two `Camera` outputs (640x400 `GRAY8`, `STRETCH`) and an `IMU` node, and links them into `VislocSlam`. `--map NAME` and `--localize NAME` resolve to `<work dir>/visloc-rs-slam/maps/NAME`. The run loop in `main.py` keeps one `RemoteConnection` and, per mode, opens the device, builds and starts the pipeline, and on a frontend switch stops it and loops; `registerPipeline` is called once only. A mode whose map cannot be loaded falls back to mapping with a `notice` for the frontend.
- [utils/maps.py](utils/maps.py) lists saved maps (from `map.json`), checks a map before loading, deletes maps, and reads and writes `mode.json`. Precedence: `--map`/`--localize` (or `VISLOC_MAP`/`VISLOC_LOCALIZE`) over `mode.json` over mapping.
- Frontend services (all answer `{"ok": ...}` with `message`, never `error`, because the viewer treats an `error` key as a transport failure): `Map State` (polled at 1 Hz), `Save Map {name, replace}`, `Load Map {name}`, `Start Mapping`, `Delete Map {name}`.
- `VislocSlam` ([utils/slam_node.py](utils/slam_node.py)) is a `ThreadedHostNode`. It owns the estimator subprocess, pairs frames, publishes the undistorted left image (as NV12 with neutral chroma: the viewer library has no GRAY8 decoder), feature annotations with the status line, and a point cloud with the VIO path (grey), the map-frame path (green) and landmarks (blue).
- [utils/visloc_backend.py](utils/visloc_backend.py) converts the device calibration to the estimator's Basalt-style JSON (pinhole after OpenCV undistortion, passed as double-sphere with `xi = alpha = 0`), pairs stereo frames with IMU intervals, and speaks the pipe protocol.
- [native/visloc_slam.rs](native/visloc_slam.rs) is compiled as an example of the `visloc-rs` crate at the pinned commit, which gives it the Basalt pipeline, `visloc_localization` and the example module `examples/basalt_map/map_files.rs` (map save/load). It runs the VIO on the main thread and, by mode (environment variables set by `NativeEstimator`):
  - `VISLOC_WORK_DB=PATH` (mapping): the online mapper on a worker thread with `OnlineNfrMapper::enable_persistence(PATH, calibration)`: features, matches and optimized poses go to SQLite (WAL), and only a working set stays in memory. visloc-rs refuses persistence when the mapper's IMU weights are non-zero, so mapper BA is visual only; the VIO still uses the IMU. The VIO frame ids start at the id the store returns;
  - `visloc_slam --build-map CALIBRATION CONFIG DATABASE DIR`: no pipe; loads every stored frame with `PersistentMap::load_frame` into an offline `NfrMapper` (features, stereo matches, optimized poses, HashBoW index), runs `match_all` (the archived temporal matches have no public reader), `build_tracks`, `setup_opt` (triangulation at the stored poses), `filter_outliers`, and writes `localization_map()` with `map_files::save`, printing a JSON summary. Poses are not re-optimized. A map with no landmarks is an error;
  - `VISLOC_LOCALIZE_MAP=DIR`: no mapper; `map_files::load`, a `BinaryLandmarkIndex`, and a worker thread that localizes every 5th cam0 image (every 2nd before the first fix) and feeds `OdomCorrection`.

## Data Flow

- Per frame the host writes one JSON line (`width`, `height`, `cameras`, `timestamp_ns`, `imu` rows `[t, gx, gy, gz, ax, ay, az]`, `initialization_imu` for the first frame) and then both images, and reads one JSON line back.
- The reply holds `pose` (`T_vio_imu`), `map_pose` (`T_map_imu`, when known), `active_state_count`, `features` (cam0 pixels), `observations_per_camera`, `vio_ms`, and by mode:
  - SLAM: `mapper` statistics (`keyframes`, `loop_pairs`, `corrections`, `landmark_count`, `landmarks`, `memory.persistent` from `persistent_stats`) and `correction_age_s`. `mapper.landmarks` (map points, at most 12,000) is included only when the mapper ingested a new packet; it is empty until the first background optimization.
  - Localization: `localization` (`attempts`, `outcomes` counts, `last_attempt` with inliers, search and latency, `seconds_since_fix`, `metres_since_fix`, `correction_set`) and, in the first reply only, `map_landmarks` (counts and at most 30,000 points).
- SLAM map pose: after each background optimization the adapter takes the newest keyframe the optimizer moved and sets `T_map_vio = T_optimized · T_raw⁻¹` (`optimized_correction`); `map_pose = T_map_vio · pose`. Before the first optimization it is the VIO pose.
- The node publishes `CAM_B` positions, `T_imu_CAM_B` applied to both poses, in the map frame without a further offset.

## Modification Guide

- `Safe to change:` frontend layout and text (keep `scripts/check_frontends.py` passing), Visualizer colours and topic names (update `TOPICS` in both `main.py` and `App.tsx`), status text, `--fps` and exposure defaults, the map size cap, the localization rate constants at the top of `visloc_slam.rs`.
- `Requires care:` image size (the adapter accepts only 640x400), the 1 ms pairing tolerance, the IMU rate, the tracked-pose heuristic in `tracking_valid`, estimator settings in [native/visloc_config.json](native/visloc_config.json) (a saved map records the mapper's detector budget; localization repeats it), the `OdomCorrection` gates.
- `Likely to break if changed blindly:` the saved-map layout (visloc-rs `map_files`), timestamp handling (exposure midpoint, device clock shared with IMU), the pipe protocol on either side, the calibration conversion and frame conventions, the visloc-rs commit pin.

## Constraints

- The adapter only accepts 640x400 images and the camera count given in the calibration.
- Camera timestamps use the exposure midpoint; IMU and camera share the device clock. Accelerometer samples are interpolated at gyroscope times, never extrapolated; gaps over 50 ms or camera gaps over 2 s stop the node.
- IMU noise and bias random walks are generic values; `cam_time_offset_ns` is 0.
- `StereoImuSynchronizer` estimates gyroscope and accelerometer biases from the first second of IMU data, if the device was still then, and subtracts them. Without this a static OAK 4 Pro's pose ran about 20 km away in 4.5 minutes.
- When the device has no camera-to-IMU calibration, `ensure_imu_extrinsics` (called in [main.py](main.py)) matches the product family (`OAK-4-D-*`, `OAK-4-PRO-*` or the NG9498 board) and sets the nominal LSM6DSV position from the matching luxonis/depthai-boards board file (`OAK-4-D.json`, `OAK-4-D-W.json`, `OAK-4-D-W-97.json`, mapped as in `batch/oak_4_d.json`) in the in-memory calibration only, logging the board. Other products without IMU calibration stop with a clear message.
- Saving (`NativeEstimator.save_map`, on a thread started by `VislocSlam.request_save`): `VACUUM INTO` copies the working database (a consistent read snapshot; the mapper commits every packet, including the poses of each merged background optimization), then the `--build-map` subprocess runs at nice 10 with 2 threads. Everything goes to `DIR.partial`, renamed to `DIR` when complete. One save at a time. With `--map`, the same runs after the estimator has stopped.
- The database keeps one camera image per near-duplicate place (`redundant_views` keep only a pose), so a saved map has fewer keyframe images and landmarks than the in-memory mapper's map of the same session; see Validation status.
- `--max-map-mb` (MiB) caps the estimator's RSS. Before persistence, with the whole map in memory, one 6-minute run of a static OAK 4 Pro on a test bench peaked at 2143 MB.
- Peripheral mode over a remote link (about 33 ms round trip) stopped on `IMU gap over 50 ms` within a minute; the host must be on the device's LAN.
- A saved map holds the calibration it was made with; loading stops the estimator when cam0's intrinsics or size differ by more than 1 %, and the app falls back to mapping with the estimator's reason.
- An exception escaping `VislocSlam.run` would abort the process (pybind `terminate`), so `run` records it in `state()["failure"]` and stops the pipeline instead.
- The OAK 4 agent kills an app 10 s after the stop request and `NativeEstimator.close` waits 8 s; a `--map` save on stop also needs the map build (about 11 s for a 384-image map on x86), so on the device it can be cut short. Save from the frontend before stopping.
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

- `Run:` `bash native/build.sh && (cd frontend && npm ci && npm run build) && python3 main.py` (peripheral) or `oakctl app run .` (standalone).
- `Success looks like:` `Pipeline started.`, then `Tracking.` and a log line every 10 s with frames/s, tracked poses, landmarks, VIO time and map size. Moving the camera moves the green trajectory; landmarks appear after about 100 keyframes.
- `Common failure meaning:` `estimator not found` means `native/build.sh` was not run; `knows nominal IMU positions only for OAK 4 D and OAK 4 Pro` means another device lacks IMU extrinsics; `The device moved during the first second` means the IMU biases were not estimated; `IMU history does not cover` or `IMU gap` means IMU samples are missing; `The estimator exited` points to `visloc-native.log` in the work directory.
- `Validation status:` standalone on an OAK 4 D FF (serial 3183151382, Luxonis OS 1.49.1, static HIL bench), prebuilt aarch64 binary, about 90-100 s per mode, all with `Pipeline started.`, 20 frames/s and a clean stop. SLAM: estimator 1.1 cores / 74 MB, Python 1.35 cores / 478 MB, 848 keyframes, map corrections every 10 s, 0 loop pairs. `VISLOC_MAP=bench`: estimator 1.5 cores / 136 MB at 924 keyframes, map saved on stop (needs the SIGTERM handler in `main.py`). `VISLOC_LOCALIZE=bench`: estimator 0.6 core / 16 MB, Python 0.56 core / 541 MB, 350 attempts and no fix, because that bench's view gave the mapper no landmarks (the map had 1004 keyframes and 0 landmarks; the previous version of this example also showed 0 landmarks and metres of drift on it that day). Offline, a 9 s recording from an OAK 4 D Pro AF saved a 72-keyframe, 47-landmark map, and localizing the same recording against it gave 25 fixes in 30 attempts (P3P 5 ms per attempt on x86). Frontend on an OAK 4 Pro AF (serial 3198988086, Luxonis OS 1.49.1, static HIL bench), standalone, driven with headless Chrome: Save map while mapping (420 keyframe images, 110 landmarks, written in 0.1 s), replace prompt for an existing name, Load and localize (restart 1.4 s from click to `Pipeline started.`), the mode kept after `oakctl app run` again, Back to mapping (1.4 s), save refused with 0 landmarks right after the restart, a damaged map falling back to mapping with the reason shown, Delete. Localizing that bench in its own map gave 0 fixes in 349 attempts. Peripheral from a remote VM: the in-process fallback restart reopened the device (about 11 s), but the run stopped on IMU gaps. Not validated: localization fixes on hardware, a moving device, loop closure, map-frame accuracy. Disk-backed mapper (this version), OAK 4 Pro W (serial 2723992347, Luxonis OS 1.49.1, static HIL bench), standalone: 10 min of mapping, estimator RSS 106-139 MB after the first minute (124 MB at the end, 5258 keyframes, map database 24 MB); a frontend save at minute 5 was refused with `the map has no landmarks yet`: the database had 1673 poses but 1 stored keyframe image, because a static camera's views are near-duplicates (`redundant_views`) and the builder needs 5-view tracks. Building with tracks of 2 gave 2 images and 26 landmarks; Load and localize of that map restarted in 1.4 s and gave 0 accepted fixes in 182 attempts (weak, 19-24 inliers); Back to mapping restarted in 1.4 s. On the device, copying a 29 MB database took 0.2 s and building a 384-image map from it took 24 s (nice 10, 2 threads, 69 MB peak) while mapping ran at 14-18 frames/s. Offline (x86), the 9 s recording replayed 10 times: the in-memory mapper peaked at 576 MB process RSS (534 keyframes, 1132 loop pairs; saved map 536 images, 5879 landmarks, 5.2 MB); the disk-backed one at 530 MB (526 keyframes, 1017 loop pairs, 139 archived loop matches; saved map 384 images, 1601 landmarks, 2.0 MB plus the 29.6 MB database, built in 10.9 s). Localizing the recording in the disk-backed map gave 26 accepted fixes in 30 attempts. A single 9 s replay stores too few distinct views for a disk-backed map (0 landmarks) where the in-memory mapper saved 47.
