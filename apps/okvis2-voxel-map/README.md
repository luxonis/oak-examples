# OKVIS2-X Voxel Map with Placed Objects

This app builds a 3D voxel map of the surroundings while you move an OAK 4 around and places the people it detects in that map. [OKVIS2-X](https://github.com/ethz-mrl/OKVIS2-X) SLAM tracks the camera's pose on the global-shutter mono pair (`CAM_B` + `CAM_C`, plus the IMU when the device calibration describes it). Depth from the same pair (DepthAI `NeuralDepth`, or the hardware `StereoDepth` with `--depth stereo`) is fused into a voxel occupancy map with that pose. A [YOLOv6 Nano](https://models.luxonis.com/luxonis/yolov6-nano/face58c4-45ab-42a0-bafc-19f9fee8a034) detector on the colour camera (`CAM_A`) finds people. Each one is placed in the map using the depth measured inside its box. The DepthAI Visualizer shows the camera view with detections and SLAM status, plus a 3D point cloud of the occupied voxels, the trajectory, and the placed objects.

It was extracted from a drone hackathon project and stripped down to the mapping part. It runs on a regular OAK 4 Pro, D or S.

## Usage

Running this example requires an **OAK 4** (RVC4) with a colour camera on `CAM_A` and the stereo pair on `CAM_B` and `CAM_C`. Refer to the [documentation](https://docs.luxonis.com/software-v3/) to set up your device if you haven't done it already.

This example runs only in [`STANDALONE` mode](#standalone-mode-rvc4-only). It starts the native OKVIS2-X SLAM program next to the Python script, and that program is built for the device's Linux.

Here is a list of all available parameters:

```
-d DEVICE, --device DEVICE
                      Optional name, DeviceID or IP of the camera to connect to. (default: None)
--fps FPS             Frame rate of the stereo pair, fed to the SLAM and the depth. (default: 10)
--slam-size SLAM_SIZE
                      Resolution of the frames the SLAM tracks, as WIDTHxHEIGHT. (default: 640x400)
--imu {auto,assume-aligned,off}
                      auto: use the IMU when the device calibration has the camera-to-IMU transform, else run the
                      SLAM vision-only. assume-aligned: without that transform, take the IMU axes as the left
                      camera's. off: vision-only. (default: auto)
--depth {neural-large,neural-medium,neural-small,stereo}
                      Depth source for the map and the detector: DepthAI NeuralDepth (small, medium or large
                      model, each at its own input size) or the hardware StereoDepth at 640x400. (default:
                      neural-large)
--depth-confidence DEPTH_CONFIDENCE
                      NeuralDepth confidence threshold (0-255); depth below it is dropped. DepthAI's default is
                      125. (default: 156)
--voxel-size VOXEL_SIZE
                      Voxel edge length in metres. (default: 0.1)
--max-range MAX_RANGE
                      Depth beyond this distance in metres is not added to the map. (default: 4.0)
--cloud-fps CLOUD_FPS
                      Depth frames per second added to the voxel map. (default: 5.0)
--classes CLASSES     Comma-separated detector classes to place in the map. (default: person)
--max-exposure-ms MAX_EXPOSURE_MS
                      Auto-exposure limit of the mono pair in milliseconds (short exposures keep features sharp
                      when moving). (default: 8.0)
--slam-detection-threshold SLAM_DETECTION_THRESHOLD
                      OKVIS2-X keypoint detection threshold (uniformity radius in pixels). Default: 50 scaled to
                      the SLAM image width (50 at 720 px, 44.4 at 640 px, as in the drone code), at least 18.
                      (default: None)
--reset-after-lost RESET_AFTER_LOST
                      Restart the SLAM once tracking has been lost for this many seconds, or at once when its
                      estimate diverges (implausible speed or position). The voxel map and the placed objects
                      start over with it. 0 disables the reset. (default: 3.0)
--slam-max-memory SLAM_MAX_MEMORY
                      Restart the SLAM (and the map) when okvis_live uses more than this many MiB. OKVIS2-X keeps
                      every keyframe, and with weak tracking nearly every frame becomes one. 0: no limit.
                      (default: 1024)
--save-ply SAVE_PLY   Write the occupied voxel centres to this PLY file when the app stops, and the map of each
                      SLAM run before a reset to NAME.1.ply, NAME.2.ply, ... (default: None)
```

The Visualizer shows two groups: `camera` (colour stream, detections, status text) and `map` (voxels coloured by height, the trajectory in cyan, placed objects as red markers). Press `c` to clear the voxel map, `r` to restart the SLAM and the map, and `q` to stop the app.

### How it works

- **Pose.** OKVIS2-X runs as a separate native process (`native/bin/okvis_live`). The script writes the stereo frame pairs, and the IMU samples, to its standard input. It reads back one pose per frame with a tracking quality: good, marginal or lost. The OKVIS configuration comes from the device calibration at start-up. The rational lens model of the mono cameras is refitted as an equidistant model when it fits within 0.2 px.
- **IMU.** OKVIS needs the transform between the IMU and the cameras. Many OAK 4 units have none in their calibration: `getImuToCameraExtrinsics` raises "IMU calibration data is not available on device yet". In that case, with `--imu auto`, the SLAM runs **vision-only** on the stereo pair and logs it. `--imu assume-aligned` uses the IMU anyway. It assumes the IMU axes equal the left camera's axes (DepthAI reports the calibrated IMU outputs in the camera's right-down-forward convention) and that there is no lever arm. Check this on your unit before you rely on it.
- **Map.** `NeuralDepth` computes depth from the mono pair with its own rectification, at the input size of the chosen model (`--depth neural-large`: 768×480, `neural-medium`: 576×360, `neural-small`: 480×300). `--depth-confidence` (default 156, as in the drone code; DepthAI's default is 125) drops low-confidence depth. `--depth stereo` uses the hardware `StereoDepth` at 640×400 instead. Five depth frames per second are turned into point clouds, thinned to one point per viewing direction, placed with the pose interpolated to the depth frame's timestamp, and added to a sparse log-odds voxel map. A voxel needs two hits to count as occupied. Rays through known voxels lower their odds, so things that move away disappear again. Depth further than `--max-range` is not used, and far hits count less (stereo depth error grows with the square of the distance). Clouds taken while tracking is lost are skipped.
- **SLAM reset.** OKVIS2-X keeps every keyframe for its pose graph and loop closures, so its memory grows with each one and is never given back. While tracking is lost nearly every frame becomes a keyframe. Two things keep this in check:
  - `native/okvis2x.patch` drops the pixels of each frame once its keypoints are extracted (OKVIS reads only the image size after that), which cuts a keyframe from about 0.6–0.8 MiB to about 0.1 MiB.
  - When tracking has been lost for `--reset-after-lost` seconds (default 3; 0 turns it off), or when the estimate diverges (faster than 8 m/s for three poses in a row outside a loop closure, a position more than 1 km out, or no pose at all for 5 s), the app restarts `okvis_live`. That frees its memory and starts a new SLAM world frame.
  - The new world frame cannot be related to the old one, so the voxel map, the trajectory and the placed objects start over with it. With `--save-ply map.ply` the map of each finished SLAM run is written to `map.1.ply`, `map.2.ply`, ... before it is cleared. The log line `SLAM reset N` gives the reason and the memory `okvis_live` used, and the status overlay shows the number of resets.
  - While tracking is only marginal (few matched keypoints, as on a static, low-texture view), OKVIS still makes nearly every frame a keyframe, so memory grows by about 1.5 MiB/s at 10 fps even with the patch. `--slam-max-memory` (default 1024 MiB) restarts the SLAM run when `okvis_live` passes that limit, so memory stays bounded at the cost of starting the map over.
- **Objects.** `SpatialDetectionNetwork` reports a 3D position for each detection: the median of the depth inside the central 30% of the box, in the colour camera frame. The app moves it into the SLAM world frame with the camera-to-camera calibration and the pose at the detection's timestamp. It merges it with an earlier object of the same class within 0.6 m. An object is shown after three sightings.
  - The drone code intersected the box's ray with the voxel map instead. That needs the map to already cover the object, and it gives nothing in front of empty space. Depth at the box uses the same depth frame, works the first time an object is seen, and keeps the map and the objects independent.

### Coordinate frames

With the IMU the map is gravity aligned, z up. Vision-only, the world frame is the left camera's pose at start-up: x right, y down, z forward. The map's colours follow height in either case.

## Standalone Mode (RVC4 only)

Running the example in standalone mode runs the app entirely on the device. To do so, first install the `oakctl` tool using the installation instructions [here](https://docs.luxonis.com/software-v3/oak-apps/oakctl).

The app can then be run with:

```bash
oakctl connect <DEVICE_IP>
oakctl app run .
```

The first build compiles OKVIS2-X and its dependencies on the device. [native/build.sh](native/build.sh) clones a fixed commit, applies the two patches in `native/` and builds `okvis_live`. On an OAK 4 the package installs and the compile take about 15 minutes (the OKVIS2-X compile itself about 9 minutes). Later builds reuse the cached build layer. To skip the on-device build, put an aarch64 Debian 12 `okvis_live` binary (built from the same sources) in `native/bin/` before running `oakctl app run .`.

The Visualizer is served from the device at `https://<DEVICE_IP>:9000`. To change the arguments, pass them in the `APP_ARGS` environment variable, for example `oakctl app run . --env APP_ARGS="--depth stereo --reset-after-lost 5"`, or edit the `entrypoint` in `oakapp.toml` (refer [here](https://docs.luxonis.com/software-v3/oak-apps/configuration/) for more information about this configuration file).

### Tests

The map, pose-pairing and object-placement logic is covered by offline tests that need only numpy:

```bash
python3 -m unittest discover -s tests -t .
```

## Related Examples

- [OKVIS2-X VI-SLAM](https://github.com/luxonis/oak-examples/tree/main/apps/okvis2-vislam): OKVIS2-X SLAM on its own, with its trajectory and landmarks.
- [Default application](https://github.com/luxonis/oak-examples/tree/main/apps/default-app): the baseline app with detections and depth.

## License and attribution

The app is released under the repository's MIT license. It downloads, patches and builds [OKVIS2-X](https://github.com/ethz-mrl/OKVIS2-X), which is under the BSD 3-Clause license: Copyright (c) 2015, Autonomous Systems Lab / ETH Zurich; Copyright (c) 2020, Smart Robotics Lab / Imperial College London; Copyright (c) 2025, Mobile Robotics Lab / Technical University of Munich and ETH Zurich. The full license text is in [native/LICENSE-OKVIS2-X](native/LICENSE-OKVIS2-X). [native/okvis_live.cpp](native/okvis_live.cpp) uses the OKVIS2-X API and is distributed under the same BSD 3-Clause terms.
