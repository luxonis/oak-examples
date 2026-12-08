# visloc-rs Visual-Inertial Odometry

Visual-inertial odometry on an OAK 4 device with [visloc-rs](https://github.com/CenekAlbl/visloc-rs), a Rust port of the Basalt VIO estimator with a sparse keyframe mapper. The example tracks features on the global-shutter `CAM_B`/`CAM_C` stereo pair, fuses them with the device IMU, and streams the tracked image, the camera trajectory and sparse map landmarks to the DepthAI Visualizer.

Intrinsics, distortion, camera-to-IMU extrinsics and the stereo baseline are read from the device calibration. The estimator runs as a native process next to the DepthAI pipeline; it is not a DepthAI node.

> **Experimental.** visloc-rs is a research estimator. The pose is not validated against ground truth on OAK 4 and is not suitable for safety-critical navigation.

## Hardware

- OAK 4 D or OAK 4 Pro (RVC4, all lens variants: AF, FF, W): the `CAM_B`/`CAM_C` global-shutter stereo pair and the IMU. Tested on OAK 4 Pro units (Luxonis OS 1.49.1). OAK 4 S has no stereo pair and is not supported.
- Keep the device still for the first two seconds after `Pipeline started.`. The example estimates the gyroscope and accelerometer biases from that interval; without it the pose drifts quickly.
- Point the cameras at a textured, well-lit scene and move the device by hand. The estimator needs motion to initialize scale and gravity well. On a dark or featureless view the pose drifts even when the device is still.
- OAK 4 D and OAK 4 Pro units without a stored camera-to-IMU calibration (the tested units had none) use the nominal IMU position from the matching [luxonis/depthai-boards](https://github.com/luxonis/depthai-boards) board file (`OAK-4-D.json`, `OAK-4-D-W.json` or `OAK-4-D-W-97.json`) and log which one. Nothing is written to the device. Other devices without IMU calibration stop with a message.

## Usage

The estimator binary must be built once. [native/build.sh](native/build.sh) downloads visloc-rs at the pinned commit `dfa304d0b355065a2156fe91ade9650d3af05936`, adds the adapter [native/visloc_vio.rs](native/visloc_vio.rs) and compiles it with Rust 1.94.0 into `native/bin/visloc_vio`.

Options of [main.py](main.py):

```
-d, --device DEVICE        Optional name, DeviceID or IP of the camera to connect to.
-fps, --fps FPS            Stereo camera frame rate (5-30). Default: 20.
--max-exposure-us US       Auto-exposure limit; shorter limits reduce motion blur. Default: 5000.
--frontend {stereo,independent}
                           'stereo' matches features between CAM_B and CAM_C; 'independent'
                           tracks each camera separately. Default: stereo.
--max-map-mb MB            Stop when the on-disk sparse map exceeds this size. Default: 2048.
--binary PATH              Estimator binary. Default: native/bin/visloc_vio.
--work-dir DIR             Directory for the estimator calibration, log and map.
                           Default: $OAKAGENT_STORAGE_APP or /tmp.
```

Open the Visualizer at `http://localhost:8082` (peripheral) or through the device's app frontend (standalone). It shows:

- `Tracked image`: the undistorted `CAM_B` image the estimator tracks on, with `Tracked features` (green points) and a status line: position, feature count, keyframes and loop pairs.
- `Trajectory and landmarks`: a 3D view with the camera path (green, current position red) and sparse landmarks (blue), in the `CAM_B` camera frame at the first tracked pose, in millimetres. Landmarks appear after the mapper's first optimization, which needs roughly 100 keyframes.

## Peripheral Mode

Runs the DepthAI pipeline and the estimator on a Linux host with the OAK 4 connected over the network or USB.

```bash
python3 -m venv venv
source venv/bin/activate
pip install -r requirements.txt
bash native/build.sh          # needs Rust (rustup) and a C compiler
python3 main.py
```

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

The estimator's calibration, log (`visloc-native.log`) and sparse map (`visloc-map.sqlite`, plus `visloc-map.final.json` after a clean stop) are written to `$OAKAGENT_STORAGE_APP/visloc-rs-vio`. The map starts fresh on every run.

## How it works

1. `Camera` nodes output 640x400 `GRAY8` frames from `CAM_B` and `CAM_C`; the `IMU` node outputs raw accelerometer and gyroscope samples at 200 Hz.
2. The `VislocVio` host node pairs left/right frames by exposure-midpoint timestamp (within 1 ms), attaches the gyroscope samples since the previous pair (accelerometer interpolated at gyroscope times), and undistorts both images to a pinhole model with the device calibration.
3. The native estimator receives one JSON header plus both images per frame over a pipe and answers with the IMU pose, tracked features and mapper statistics. The mapper refines keyframes in a background thread and stores them in SQLite.
4. The node converts the pose to the `CAM_B` frame and publishes the image, annotations and point cloud.

A pose counts as tracked once the estimator is initialized and sees at least 20 features. This is a display heuristic, not an accuracy estimate. IMU noise densities and bias random walks are generic values, not per-device calibration. Gyroscope and accelerometer biases are estimated once from the still first second and subtracted from every sample.

## Source and licence

The native adapter [native/visloc_vio.rs](native/visloc_vio.rs) is derived from visloc-rs `examples/oak4_live.rs` and is licensed under MIT OR Apache-2.0 ([native/LICENSE-MIT](native/LICENSE-MIT), [native/LICENSE-APACHE](native/LICENSE-APACHE)). The estimator configuration [native/visloc_config.json](native/visloc_config.json) comes from the same work. visloc-rs and its Basalt port carry their own licence and notice files, which `native/build.sh` downloads with the source.
