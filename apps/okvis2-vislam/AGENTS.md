# AGENTS.md

## Summary

This is the reference for running a third-party C++ SLAM system on the OAK 4 CPU next to a DepthAI pipeline. It runs OKVIS2-X visual-inertial SLAM on the `CAM_B`/`CAM_C` stereo pair and the IMU. All geometry comes from the device calibration. Results are shown in the DepthAI Visualizer as an image with status text and as trajectory and landmark point clouds.

## Use This Example When

- You need 6-DoF visual-inertial odometry or SLAM computed on an OAK 4 without a host computer.
- You want to turn the device calibration (intrinsics, stereo extrinsics, camera-to-IMU) into a SLAM configuration.
- You want a pattern for shipping a cross-compiled native binary in an OAK app and streaming frames and IMU data to it.
- You want to publish a growing 3D map to the Visualizer as `PointCloudData`.

## Do Not Use This Example When

- You need a dense 3D reconstruction or occupancy map: OKVIS2-X here produces sparse landmarks only.
- You need it on RVC2 or in peripheral mode: `okvis_live` is an aarch64 binary run inside the OAK app.
- You need a ROS interface: see the ROS examples instead.

## Quick Facts

- `Category:` `apps/okvis2-vislam`
- `Shape:` `script`
- `Primary task:` visual-inertial SLAM (OKVIS2-X) on device
- `Entrypoint:` [main.py](main.py)
- `Standalone path:` [oakapp.toml](oakapp.toml)
- `Frontend:` none
- `Runs on:` RVC4 standalone
- `Requires:` OAK 4 with stereo on `CAM_B`/`CAM_C` and an IMU; device calibration with IMU extrinsics; `okvis_live` is compiled on the device during the first `oakctl app run .` (about 13 minutes), or cross-built into `okvis/bundle/` by [okvis/build.sh](okvis/build.sh)
- `Input:` `CAM_B` + `CAM_C` GRAY8 (default 640x400 at 15 fps), IMU accelerometer + gyroscope at 200 Hz
- `Output:` `Camera (CAM_B)`, `Tracking status`, `Trajectory`, `Landmarks`
- `Models:` none
- `Visualizer / UI:` DepthAI Visualizer

## Read First

- [main.py](main.py): device checks, configuration from calibration, pipeline, Visualizer topics
- [utils/okvis_config.py](utils/okvis_config.py): calibration to OKVIS2-X YAML, the rational-to-equidistant refit, camera-to-IMU transform
- [utils/slam_node.py](utils/slam_node.py): host node feeding OKVIS and building Visualizer messages
- [utils/okvis_process.py](utils/okvis_process.py): `okvis_live` subprocess and its binary record protocol
- [okvis/okvis_live.cpp](okvis/okvis_live.cpp): the C++ side of the protocol
- [okvis/build_on_device.sh](okvis/build_on_device.sh): on-device build of `okvis_live` (an `oakapp.toml` build step)
- [okvis/build.sh](okvis/build.sh): optional cross-build and bundling on an x86-64 PC
- [okvis/okvis2_template.yaml](okvis/okvis2_template.yaml): estimator settings
- [oakapp.toml](oakapp.toml): base image and entrypoint (`OKVIS_ARGS` passes arguments)

## Architecture

- A `Camera` node per stereo socket requests GRAY8 at the configured size and rate; a `Sync` node pairs them within 10 ms.
- An `IMU` node streams raw accelerometer and gyroscope samples at 200 Hz.
- The `OkvisSlam` `ThreadedHostNode` starts `okvis/bundle/okvis_live` with the generated config and writes frame sets and IMU samples to its stdin.
- `okvis_live` runs OKVIS2-X `ThreadedSlam` (non-blocking, frames are dropped rather than queued). It writes poses, updated past states and landmarks on stdout.
- A reader thread in `OkvisProcess` parses the output. The host node keeps the trajectory and up to 100 000 landmarks.
- The host node publishes the `CAM_B` frame and status annotations per frame, and the point clouds twice per second.
- When tracking is LOST or the estimate diverges (over 20 m/s, or over 10 km from the origin) for `--reset-after-lost` seconds, the host node kills `okvis_live`, clears the map and starts a new one.

## Data Flow

- `CAM_B + CAM_C -> Sync -> OkvisSlam -> okvis_live (stdin 'F')`
- `IMU -> OkvisSlam -> okvis_live (stdin 'I')`
- `okvis_live (stdout 'P', 'U', 'L', 'S') -> OkvisSlam -> Camera (CAM_B), Tracking status, Trajectory, Landmarks`

## Modification Guide

- `Safe to change:` default resolution and FPS, point-cloud colours and publish period, status text, values in `okvis/okvis2_template.yaml` (or per run with `--okvis KEY=VALUE`)
- `Requires care:` the record layout in `utils/okvis_process.py` and `okvis/okvis_live.cpp` must change together; timestamps must share the device clock; camera order must match the config's camera order
- `Likely to break if changed blindly:` the camera-to-IMU chain in `make_config`, units (calibration is in cm, OKVIS in m), the OKVIS commit pinned in `okvis/build.sh` and `okvis/build_on_device.sh` (patches apply to it), the Debian 12 package lists in `oakapp.toml`, the Debian 12 cross image (libraries must match `luxonis/oakapp-base`)

## Common Adaptations

- `To try loop closure:` pass `--loop-closure` (experimental, see Constraints)
- `To use other cameras:` change `SOCKETS` in [main.py](main.py); the config builder handles any number of calibrated cameras
- `To send poses elsewhere:` handle the `'P'` records in `OkvisSlam._on_record`
- `To change the OKVIS version:` update the commit in [okvis/build.sh](okvis/build.sh) and [okvis/build_on_device.sh](okvis/build_on_device.sh) and refresh [okvis/patches/okvis2x.patch](okvis/patches/okvis2x.patch)

## Constraints

- RVC4 standalone only.
- `okvis/bundle/` is not committed. Without it the first `oakctl app run .` compiles OKVIS2-X on the device (about 13 minutes); `okvis/build.sh` cross-builds it on a PC instead.
- The camera-to-IMU transform comes from the device calibration; without it the app runs vision-only.
- `okvis_live` memory grows for as long as it runs. OKVIS2-X keeps every keyframe, and with the patch in `okvis/patches/okvis2x.patch`, which drops their image pixels, each costs about 0.1 MiB. While lost it makes about one per frame; the reset-when-lost restart bounds that. While tracking, per-frame bookkeeping still adds about 2.7 KiB per frame (about 145 MiB per hour at 15 fps), which nothing caps.
- Loop closure is off by default: with it on, a static OAK 4 Pro diverged to kilometres within minutes in two of three runs.
- OKVIS needs motion to initialise and texture to track; a static, textureless view stays at *marginal* or *initialising*.

## Related Examples

- [apps/default-app](https://github.com/luxonis/oak-examples/tree/main/apps/default-app): use this for a basic standalone app with stereo depth and detections
- [tutorials/camera-depth](https://github.com/luxonis/oak-examples/tree/main/tutorials/camera-depth): use this when you need only stereo depth
- [apps/measure-anything](https://github.com/luxonis/oak-examples/tree/main/apps/measure-anything): use this when you need dense point clouds rather than a sparse SLAM map

## Validation

- `Hardware check:` run on an OAK 4 Pro/D/S, wait for *tracking good/marginal*, move the device around a textured room and back to the start, and check the trajectory returns near its origin.
- `Run:` `oakctl app run .` (or `./okvis/build.sh` first, to skip the on-device compile)
- `Success looks like:` the log shows `Pipeline started.` and status lines with the SLAM rate close to the camera rate; the Visualizer shows four topics and a growing map.
- `Common failure meaning:` `okvis_live is missing` means the build step was skipped; `okvis_live exited` means a config or library mismatch (see the glog lines above it); repeated `reset N, restarting okvis_live` warnings mean OKVIS keeps losing tracking (texture, motion, IMU extrinsics); a fast-growing position while static means wrong IMU extrinsics or too few features.
