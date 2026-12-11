# AGENTS.md

## Summary

RVC4 standalone app that builds a 3D voxel map from NeuralDepth (or StereoDepth) point clouds while an OAK 4 is moved around, and places detected people in that map as 3D markers. OKVIS2-X SLAM runs as a native child process on the mono stereo pair (`CAM_B` + `CAM_C`, plus the IMU when the calibration has its extrinsics) and gives the pose. The depth clouds are fused into a numpy log-odds voxel map with that pose. A YOLOv6 Nano `SpatialDetectionNetwork` on `CAM_A` gives the detections a 3D position from the same depth. Everything is shown in the DepthAI Visualizer.

## Use This Example When

- You need a reference for running a native SLAM program next to a DepthAI pipeline in an OAK app and feeding it frames and IMU samples over a pipe.
- You want to fuse stereo depth into a world-frame map with an external pose source.
- You need to place detections in a world frame using `SpatialDetectionNetwork` coordinates and a pose.
- You need a pattern for building native C++ dependencies on the device with `prepare_build_container` and `build_steps`.

## Do Not Use This Example When

- You only need SLAM output without a map; use the OKVIS2-X VI-SLAM example linked below.
- You need peripheral mode or RVC2; the native runner is built for the device's Debian 12 arm64 only.
- You need dense meshes, TSDF surfaces or metric accuracy guarantees; this is a 10 cm occupancy map for visualisation.
- You need a custom web UI; this app uses the DepthAI Visualizer only.

## Quick Facts

- `Category:` `apps/okvis2-voxel-map`
- `Shape:` `standalone`
- `Primary task:` SLAM-posed voxel mapping with detected objects placed in 3D
- `Entrypoint:` [main.py](main.py)
- `Standalone path:` [oakapp.toml](oakapp.toml)
- `Frontend:` none
- `Runs on:` RVC4 standalone only
- `Requires:` OAK 4 with colour `CAM_A` and a global-shutter mono pair on `CAM_B` / `CAM_C`; internet access for the first build (OKVIS2-X sources, Debian packages, zoo model)
- `Input:` `CAM_B` + `CAM_C` mono frames, IMU (when calibrated), `CAM_A` colour frames
- `Output:` Visualizer topics `Camera`, `Detections`, `Status` (group `camera`) and `Voxel map` (group `map`); optional PLY file of the occupied voxel centres
- `Models:` [depthai_models/yolov6_nano_r2_coco.RVC4.yaml](depthai_models/yolov6_nano_r2_coco.RVC4.yaml)
- `Visualizer / UI:` DepthAI Visualizer via `dai.RemoteConnection`

## Read First

- [main.py](main.py): device checks, OKVIS config generation, frame transforms, pipeline wiring, periodic log
- [utils/map_node.py](utils/map_node.py): host node that feeds the SLAM, turns depth into clouds and handles detections
- [utils/mapper.py](utils/mapper.py): pairs clouds with interpolated SLAM poses and integrates them
- [utils/voxel_map.py](utils/voxel_map.py): sparse log-odds voxel map with ray carving
- [utils/objects.py](utils/objects.py): places and merges detected objects in the world frame
- [utils/okvis_cfg.py](utils/okvis_cfg.py): OKVIS2-X YAML from the DepthAI calibration, IMU extrinsics handling
- [utils/slam.py](utils/slam.py): child process (restartable), stdin/stdout record protocol, stereo pairing, the lost/diverged watchdog
- [utils/reset.py](utils/reset.py): restarts the SLAM after a loss or divergence and clears the map and objects with it
- [native/okvis_live.cpp](native/okvis_live.cpp) and [native/build.sh](native/build.sh): the native runner and its on-device build

## Architecture

- `main.py` reads the calibration, writes the OKVIS2-X YAML to `/tmp`, and decides whether the IMU is used (`--imu`).
- The DepthAI pipeline has two mono `Camera` nodes, `NeuralDepth` (`--depth`, default LARGE at 768×480; `stereo` selects `StereoDepth` at 640×400), a colour `Camera` feeding `SpatialDetectionNetwork` with the same depth, an `IMU` node, and the `MapNode` host node.
- `MapNode` pairs left/right SLAM frames by device timestamp and writes them, with the IMU batches, to `okvis_live`. Poses come back on a reader thread into `Mapper.on_pose`.
- `MapNode` back-projects depth frames (at `--cloud-fps`) into clouds and queues them in `Mapper`. A worker thread integrates each cloud once the SLAM pose at its timestamp is known.
- Detections of the selected classes go to `ObjectMap`, which waits for the pose and merges sightings into objects.
- Once per second `MapNode` publishes one coloured `PointCloudData` with the voxels, the trajectory and object markers. With each detection message it publishes a status `ImgAnnotations` overlay.

## Data Flow

- `CAM_B + CAM_C (GRAY8, --slam-size) -> MapNode -> okvis_live stdin -> poses -> Mapper`
- `IMU (200 Hz, calibrated) -> MapNode -> okvis_live stdin` (only when the IMU is used)
- `CAM_B + CAM_C -> NeuralDepth (or StereoDepth) -> MapNode -> clouds -> Mapper -> VoxelMap`
- `CAM_A -> SpatialDetectionNetwork (+ the same depth) -> MapNode -> ObjectMap`
- `MapNode -> Voxel map (PointCloudData, mm) and Status (ImgAnnotations) -> Visualizer`

## Modification Guide

- `Safe to change:` voxel size, max range, cloud rate, classes to place, colours, map publish rate, merge radius and sightings in `utils/objects.py`
- `Depth options:` `--depth neural-large|neural-medium|neural-small|stereo`, `--depth-confidence` (NeuralDepth only)
- `SLAM options:` `--reset-after-lost` (seconds; 0 disables the reset), `--slam-max-memory` (MiB; 0: no limit), `--slam-detection-threshold`; under `oakctl` pass options in `APP_ARGS`
- `Requires care:` frame transforms in `main.py` and `MapNode` (depth is in the rectified left frame, detections in the `CAM_A` frame, the SLAM sensor frame is the IMU or `CAM_B`), timestamp clocks (all host-synchronised `getTimestamp()`), `--slam-size` (OKVIS detection threshold scales with width)
- `Likely to break if changed blindly:` the stdin/stdout record layout shared by `utils/slam.py` and `native/okvis_live.cpp`, the OKVIS commit and patches in `native/`, the apt package lists in `oakapp.toml`

## Common Adaptations

- `To place other objects:` pass `--classes` with COCO class names, or swap the model YAML in [depthai_models/](depthai_models/)
- `To export the map:` use `--save-ply` in the `oakapp.toml` entrypoint and copy the file from the device
- `To use the IMU on a device without IMU extrinsics:` try `--imu assume-aligned` after checking the axes on your unit
- `To skip the on-device compile:` put a prebuilt aarch64 `okvis_live` in `native/bin/`

## Constraints

- RVC4 standalone only. The first build compiles OKVIS2-X on the device (about 15 minutes with package installs) and needs internet access.
- Without IMU extrinsics in the calibration the SLAM runs vision-only; the map is then in the first left camera frame (y down), not gravity aligned.
- Depth from the 7.5 cm baseline is only reliable to a few metres; `--max-range` defaults to 4 m. In dark or textureless scenes NeuralDepth at confidence 156 keeps very little depth; lower `--depth-confidence` or try `--depth stereo`.
- Clouds and detections are dropped while tracking is lost or when no pose is available within 3 s.
- OKVIS2-X never frees keyframes. `native/okvis2x.patch` drops their pixels (about 0.1 MiB left per keyframe), and a reset after `--reset-after-lost` seconds of lost tracking restarts `okvis_live`, as does `okvis_live` passing `--slam-max-memory`; the map, trajectory and objects start over in the new SLAM world frame. With marginal tracking nearly every frame is a keyframe, so without the memory limit `okvis_live` grows by about 1.5 MiB/s.

## Non-Obvious Repo Conventions

- `native/bin/` is created at build time and is git-ignored.
- The offline tests in [tests/](tests/) import `utils` and need numpy only: `python3 -m unittest discover -s tests -t .`

## Related Examples

- [OKVIS2-X VI-SLAM](https://github.com/luxonis/oak-examples/tree/main/apps/okvis2-vislam): the SLAM part on its own
- [Default application](https://github.com/luxonis/oak-examples/tree/main/apps/default-app): baseline detections and depth app
- [Measure anything](https://github.com/luxonis/oak-examples/tree/main/apps/measure-anything): point clouds in the Visualizer

## Validation

- Run the offline tests: `python3 -m unittest discover -s tests -t .`
- Run on an OAK 4 with `oakctl app run .` and check the log for `Pipeline started.`, the IMU decision line, and the 10 s stats line (stereo pairs, depth and detector rates, SLAM poses, keyframes, resets and quality, okvis_live and Python memory, voxel counts, placed objects). Press `r` in the Visualizer to check that a SLAM reset restarts tracking and clears the map.
- In the Visualizer, move the device slowly: the `Voxel map` group should grow and stay consistent when you return to a place; people should appear as red markers after three sightings.
