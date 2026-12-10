# visloc-rs Visual-Inertial SLAM

Visual-inertial SLAM on an OAK 4 device with [visloc-rs](https://github.com/CenekAlbl/visloc-rs), a Rust port of the Basalt VIO estimator with a sparse keyframe mapper and map-based localization. The example tracks features on the global-shutter `CAM_B`/`CAM_C` stereo pair, fuses them with the device IMU, builds a sparse map, saves it while it runs, and can later localize against a saved map. Its frontend shows the tracked image, the odometry and map-frame trajectories and the map landmarks, and has controls to save, list, load and delete maps.

Intrinsics, distortion, camera-to-IMU extrinsics and the stereo baseline are read from the device calibration. The estimator runs as a native process next to the DepthAI pipeline; it is not a DepthAI node.

> **Experimental.** visloc-rs is a research estimator. The pose is not validated against ground truth on OAK 4 and is not suitable for safety-critical navigation.

## Hardware

- OAK 4 D or OAK 4 Pro (RVC4, all lens variants: AF, FF, W): the `CAM_B`/`CAM_C` global-shutter stereo pair and the IMU. Tested on OAK 4 Pro units (Luxonis OS 1.49.1). OAK 4 S has no stereo pair and is not supported.
- Keep the device still for the first two seconds after `Pipeline started.`. The example estimates the gyroscope and accelerometer biases from that interval; without it the pose drifts quickly.
- Point the cameras at a textured, well-lit scene and move the device by hand. A map needs landmarks, which the mapper triangulates from views taken from different places; a map saved with none is refused. The estimator needs motion to initialize scale and gravity well. On a dark or featureless view the pose drifts even when the device is still.
- OAK 4 D and OAK 4 Pro units without a stored camera-to-IMU calibration (the tested units had none) use the nominal IMU position from the matching [luxonis/depthai-boards](https://github.com/luxonis/depthai-boards) board file (`OAK-4-D.json`, `OAK-4-D-W.json` or `OAK-4-D-W-97.json`) and log which one. Nothing is written to the device. Other devices without IMU calibration stop with a message.

## Modes

| Mode         | Started by                                                  | What runs                                             | Map                                                                                                    |
| ------------ | ----------------------------------------------------------- | ----------------------------------------------------- | ------------------------------------------------------------------------------------------------------ |
| Mapping      | `python3 main.py`, or **Back to mapping** in the frontend   | VIO and the online mapper                             | New, in a database on disk. **Save map** writes it to `maps/NAME` at any time while mapping continues. |
| Mapping      | `python3 main.py --map NAME`                                | VIO and the online mapper                             | As above, and also saved as `maps/NAME` when the app stops cleanly.                                    |
| Localization | `python3 main.py --localize NAME`, or **Load and localize** | VIO, corrected into the frame of the saved map `NAME` | Read only; nothing new is mapped.                                                                      |

Without `--map` or `--localize` (or `VISLOC_MAP` / `VISLOC_LOCALIZE`), the app starts in the mode last chosen in the frontend, which it keeps in `mode.json`, so a localization run comes back in localization after the app or the device restarts. The options win over that file.

**Mapping.** The mapper refines keyframes in the background and closes loops. After each background optimization the example takes the newest keyframe the optimization moved and sets the correction `T_map_vio = T_map_imu(optimized) · T_vio_imu(raw)⁻¹`; every VIO pose after that is shown as `T_map_vio · T_vio_imu`. Until the first optimization (roughly 100 keyframes) the map frame is the VIO frame.

**Map storage.** The mapper keeps its map in a SQLite database, `visloc-work.sqlite` in the app storage, and only a working set of recent and recalled keyframes in memory (visloc-rs persistent mapping). The database holds every keyframe's features, its matches and its latest optimized pose; each mapping run starts a new one. In this mode visloc-rs optimizes the map from visual constraints only; the VIO still uses the IMU. Near-duplicate views of an already stored place keep only their pose. A camera that stays in one place therefore stores few keyframe images, and its map can stay without landmarks: move the device so it sees the scene from different places.

**Saving.** **Save map** copies the database with SQLite's `VACUUM INTO`, a consistent snapshot taken while the mapper keeps writing, then builds a localization map from the copy in a separate, lower-priority process: it matches the stored keyframes again, triangulates the tracks at the optimized poses and drops reprojection outliers. Both go to `maps/NAME.partial`, which is renamed to `maps/NAME` when complete, so a half-written map never replaces a complete one. Tracking does not wait for it; the result (keyframe images, landmarks, or the reason it was refused) appears in the frontend when the build finishes. A save with no landmarks yet is refused. With `--map NAME` a clean stop (Ctrl+C in peripheral mode, `oakctl app stop` or the Visualizer's `q` in standalone) builds the map from the database after the estimator has stopped. The map is the visloc-rs localization map format: a COLMAP text model (`sparse/`), one ORB descriptor per landmark, `images.csv` and `map.json` with the camera-to-IMU extrinsics, plus the database copy (`database.sqlite`). It opens in COLMAP. `--max-map-mb` (MiB) stops the app if the estimator's resident memory exceeds the limit.

**Localization (`--localize NAME`).** Every 5th frame (every 2nd until the first fix) the left image goes through the mapper's own keyframe frontend (Shi-Tomasi corners, ORB descriptors) and is localized against the saved map's landmarks with P3P RANSAC, on a worker thread so the VIO keeps its rate. While the last fix is recent (5 s, 2 m), landmarks are matched only within 20 px of where the corrected VIO projects them; otherwise the whole map is searched. A localization with at least 30 inliers is a fix; one with 15-29 is weak and only helps to set the first correction. `visloc_localization::OdomCorrection` turns the fixes into a gravity-aligned yaw-and-translation correction, map ← VIO: it starts once two fixes agree within 10 cm, accepts a fix within 15 cm and 3° of the corrected pose (wider by 5 cm and 1° per metre travelled since the last fix), averages the fixes of the last 5 s, and replaces itself when three rejected fixes agree. These are the defaults of visloc-rs `basalt_euroc_localize_demo --vio`. A saved map only fits the camera that made it. When a map cannot be loaded (another calibration, a damaged or missing map), the app switches back to mapping and the frontend shows why.

## Usage

The estimator binary must be built once. [native/build.sh](native/build.sh) downloads visloc-rs at the pinned commit `dfa304d0b355065a2156fe91ade9650d3af05936`, adds the adapter [native/visloc_slam.rs](native/visloc_slam.rs) to it and compiles it with Rust 1.94.0 into `native/bin/visloc_slam`.

Options of [main.py](main.py):

```
-d, --device DEVICE        Optional name, DeviceID or IP of the camera to connect to.
-fps, --fps FPS            Stereo camera frame rate (5-30). Default: 20.
--max-exposure-us US       Auto-exposure limit; shorter limits reduce motion blur. Default: 5000.
--frontend {stereo,independent}
                           'stereo' matches features between CAM_B and CAM_C; 'independent'
                           tracks each camera separately. Default: stereo.
--map NAME                 Also save the map as NAME when the app stops cleanly.
--localize NAME            Localize against the saved map NAME instead of mapping.
--max-map-mb MB            Stop when the estimator's resident memory exceeds this.
                           Default: 2048.
--binary PATH              Estimator binary. Default: native/bin/visloc_slam.
--work-dir DIR             Directory for the estimator calibration, log, mode and maps.
                           Default: $OAKAGENT_STORAGE_APP or /tmp.
--frontend-dir DIR         Built frontend to serve on port 8082. Default: frontend/dist.
--no-frontend              Do not serve the frontend (use a separate frontend server).
```

Map names use letters, digits, `_` and `-`. In standalone mode `oakctl app run` passes no options; set the mode with environment variables instead: `oakctl app run . --env VISLOC_MAP=desk` or `oakctl app run . --env VISLOC_LOCALIZE=desk`.

## Frontend

Open `http://localhost:8082` (peripheral) or the app frontend link that `oakctl app run` prints (standalone, `http://DEVICE_IP:9000`). The page is a React app in [frontend/](frontend) built on `@luxonis/depthai-viewer-common`. The header shows the current mode and map. The side column has:

- **Status**: the tracking status line and, while mapping, keyframes, landmarks and loop pairs.
- **Save map** (mapping): a name and a Save button. Saving to an existing name asks to replace it.
- **Localization** (localizing): **Back to mapping** starts a new map.
- **Saved maps**: every map in `maps/` with its save time, keyframe images and landmarks, each with **Load and localize** and **Delete**.

**Load and localize** and **Back to mapping** restart the app into the other mode without leaving the process: the backend writes the new mode to `mode.json`, stops the pipeline and the estimator, opens the device again and builds the pipeline for the new mode. The frontend stays connected and shows `Restarting` meanwhile. On an OAK 4 Pro in standalone mode this took 1.4-1.5 s from the click to `Pipeline started.`; loading a map then takes a few more seconds before the first localization attempt. The same restart works in peripheral mode, where reopening a networked device took about 11 s.

The streams:

- `Tracked image`: the undistorted `CAM_B` image the estimator tracks on, with `Tracked features` (green points) and a status line.
  - SLAM: map-frame position, keyframes, loop pairs, time since the last map correction, feature count.
  - Localization: map-frame position (once localized), accepted fixes out of attempts, the last attempt's outcome and inlier count, time and VIO distance since the last accepted fix, feature count.
- `Trajectories and landmarks`: a 3D view, in millimetres, of `CAM_B` positions: the raw VIO path (grey), the map-frame path (green, current position red) and landmarks (blue): the live map's in SLAM, the saved map's in localization. The frame is the gravity-aligned map frame (z up), which is the VIO frame of the mapping run. In localization the grey path stays in this run's own VIO frame, so it is offset from the map until the green path appears.

The log reports every 10 s the frame rate, tracked poses, landmarks, VIO time, unpaired frames, the map or estimator size and the status line, and in localization each fix that was not discarded (`Map fix accepted: 41 inliers, projection search, 12 ms.`).

## Peripheral Mode

Runs the DepthAI pipeline and the estimator on a Linux host with the OAK 4 connected over the network or USB.

```bash
python3 -m venv venv
source venv/bin/activate
pip install -r requirements.txt
bash native/build.sh          # needs Rust (rustup) and a C compiler
(cd frontend && npm ci && npm run build)
python3 main.py               # open http://localhost:8082, walk around, Save map
```

Over a network link the host must read the IMU without stalls: the estimator stops on an IMU gap over 50 ms. On a remote link with about 33 ms round trip the run stopped on such a gap within a minute; run the host on the same LAN as the device.

## Standalone Mode (RVC4 only)

Runs entirely on the device. Install [oakctl](https://docs.luxonis.com/software-v3/oak-apps/oakctl) and run:

```bash
oakctl app run .
```

The app build compiles visloc-rs on the device, which took about 1.5 minutes on an OAK 4 Pro plus the source download. To skip that, cross-build a static aarch64 binary on an x86_64 Linux machine with [Zig 0.14.1](https://ziglang.org/download/) on `PATH` before running the app:

```bash
bash native/build.sh --target aarch64
oakctl app run .
```

The app build also builds the frontend (Node 24 in the build container). Files go to `$OAKAGENT_STORAGE_APP/visloc-rs-slam`: the estimator's calibration and log (`visloc-native.log`), the mapping database (`visloc-work.sqlite`), the mode last chosen in the frontend (`mode.json`) and saved maps under `maps/NAME`. Saved maps stay between runs and app updates.

## How it works

1. `Camera` nodes output 640x400 `GRAY8` frames from `CAM_B` and `CAM_C`; the `IMU` node outputs raw accelerometer and gyroscope samples at 200 Hz.
2. The `VislocSlam` host node pairs left/right frames by exposure-midpoint timestamp (within 1 ms), attaches the gyroscope samples since the previous pair (accelerometer interpolated at gyroscope times), and undistorts both images to a pinhole model with the device calibration.
3. The native estimator receives one JSON header plus both images per frame over a pipe and answers with the VIO pose, the map-frame pose, tracked features and mapper or localization statistics. The mapper and the localizer each run on their own thread.
4. The node converts the poses to the `CAM_B` frame and publishes the image (as NV12, which the frontend decodes), annotations and point cloud.
5. Frontend controls are `RemoteConnection` services in [main.py](main.py): `Map State` (polled once a second), `Save Map`, `Load Map`, `Start Mapping` and `Delete Map`. A save copies the mapper's database and runs `visloc_slam --build-map` on the copy, on a thread of the host node.

A pose counts as tracked once the estimator is initialized and sees at least 20 features. This is a display heuristic, not an accuracy estimate. IMU noise densities and bias random walks are generic values, not per-device calibration. Gyroscope and accelerometer biases are estimated once from the still first second and subtracted from every sample.

## Source and licence

The native adapter [native/visloc_slam.rs](native/visloc_slam.rs) is derived from visloc-rs `examples/oak4_live.rs` and `examples/basalt_euroc_localize_demo.rs` and is licensed under MIT OR Apache-2.0 ([native/LICENSE-MIT](native/LICENSE-MIT), [native/LICENSE-APACHE](native/LICENSE-APACHE)). It reads and writes maps with visloc-rs `examples/basalt_map/map_files.rs` from the downloaded source. The estimator configuration [native/visloc_config.json](native/visloc_config.json) comes from the same work. visloc-rs and its Basalt port carry their own licence and notice files, which `native/build.sh` downloads with the source.
