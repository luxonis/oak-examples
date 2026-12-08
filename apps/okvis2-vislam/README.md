# OKVIS2-X Visual-Inertial SLAM

This application runs [OKVIS2-X](https://github.com/ethz-mrl/OKVIS2-X) visual-inertial SLAM on the OAK 4 itself. It feeds the global-shutter stereo pair (`CAM_B` + `CAM_C`) and the on-board IMU into OKVIS2-X, running on the device CPU. The tracked camera image, the status of the estimator and a 3D view of the trajectory and the landmark map are shown in the DepthAI Visualizer.

Every piece of geometry comes from the calibration stored on the device:

- the camera intrinsics and distortion;
- the `CAM_B` → `CAM_C` extrinsics;
- the camera-to-IMU transform.

Nothing is hardcoded for a particular unit.

## Demo

Open `http://<device IP>:8082` while the app runs. The **slam** group shows the `CAM_B` image with the tracking status overlaid. The **map** group shows the trajectory (orange, newest pose red) and the landmarks (coloured by height) as point clouds.

## Usage

Running this example requires an **OAK 4** (RVC4) device with the stereo pair on `CAM_B` and `CAM_C` and an IMU (OAK 4 Pro, OAK 4 D, OAK 4 S). Refer to the [documentation](https://docs.luxonis.com/software-v3/) to set up your device if you haven't done it already.

The example runs only in [`STANDALONE` mode](#standalone-mode-rvc4-only): OKVIS2-X is cross-compiled for the device CPU and runs next to the pipeline in the app container.

Here is a list of all available parameters:

```
-d DEVICE, --device DEVICE
                      Optional name, DeviceID or IP of the camera to connect to. (default: None)
-fps FPS, --fps FPS   Camera frame rate. (default: 15.0)
-r RESOLUTION, --resolution RESOLUTION
                      Image size fed to OKVIS2-X, WIDTHxHEIGHT. (default: 640x400)
--no-imu              Run vision-only, without the IMU. (default: False)
--loop-closure        Enable OKVIS2-X loop closure (experimental: diverged on a
                      static OAK 4 Pro in testing). (default: False)
--reset-after-lost SECONDS
                      Restart OKVIS2-X with a new map once tracking has been
                      lost or the estimate has diverged for this many seconds.
                      0 disables. (default: 3.0)
--okvis KEY=VALUE     Override a single-line OKVIS2-X setting of okvis/okvis2_template.yaml, e.g. --okvis
                      max_num_keypoints=400. Repeat for more. (default: [])
```

## Standalone Mode (RVC4 only)

### 1. Build OKVIS2-X for the device

`okvis_live`, the small OKVIS2-X runner this example talks to, is not committed. There are two ways to get it.

**On the device (default).** With no `okvis/bundle/okvis_live`, `oakctl app run .` builds it while it builds the app. `okvis/build_on_device.sh` clones OKVIS2-X at the pinned commit, applies `okvis/patches/` and compiles against the Debian 12 packages that `oakapp.toml` installs. The first run takes about 13 minutes on an OAK 4 (about 10 of them compiling OKVIS2-X); later runs reuse the cached build layer.

**Cross-compiled on a PC (faster).** Build it once with

```bash
./okvis/build.sh
```

and the on-device build is skipped. The script:

1. clones OKVIS2-X at the commit the patches apply to, with its submodules;
2. applies `okvis/patches/`;
3. cross-compiles `okvis/okvis_live.cpp` for aarch64 in a Debian 12 Docker image (`okvis/Dockerfile.cross`, the distribution of `luxonis/oakapp-base`);
4. collects the binary, its shared libraries, the loop-closure vocabulary and the OKVIS2-X licence in `okvis/bundle/`.

It needs an x86-64 Linux host with Docker, git and about 10 GB of free disk. It takes about 10 minutes on 8 cores. The bundle is about 240 MB, mostly OpenCV, PCL and VTK libraries that OKVIS2-X links.

### 2. Run the app

Running the example in standalone mode builds and deploys it as an OAK app, so all processing runs on the device.

Install [oakctl](https://docs.luxonis.com/software-v3/oak-apps/oakctl), then run:

```bash
oakctl connect <DEVICE_IP>
oakctl app run .
```

To pass arguments to the app, set `OKVIS_ARGS`:

```bash
oakctl app run . --env "OKVIS_ARGS=--resolution 480x300 --okvis max_num_keypoints=400"
```

Once the app is built and running, open the DepthAI Visualizer at `http://<DEVICE_IP>:8082`.

### Tips

- The app runs visual-inertial odometry by default. `--loop-closure` enables OKVIS2-X place recognition and loop closure, but in testing on a static OAK 4 Pro the estimate diverged after one to three minutes in two of three runs, so it is off by default.

- When tracking is lost, or the estimate runs away (faster than 20 m/s or farther than 10 km from the start), for `--reset-after-lost` seconds (3 by default), the app restarts `okvis_live`. The status shows *reset N after tracking was lost, reinitialising*, the map starts over at the origin, and OKVIS re-initialises in about a second. Without a reset, OKVIS2-X makes a keyframe almost every frame while lost and keeps every keyframe, so its memory grows by about 100 MiB per minute until the device runs out.

- OKVIS2-X needs a few seconds of camera motion to initialise. The status shows *initialising* until the first estimate.

- Point the cameras at a textured scene. The status reads *marginal* when tracks cover less than 30 % of the image, and *LOST* when only one or no keypoint is matched.

- Lower `--resolution` (for example `480x300`) or `--fps` if the SLAM rate in the status falls well below the camera rate.

## How it works

1. `main.py` reads the device calibration and writes an OKVIS2-X configuration from it and from `okvis/okvis2_template.yaml` (see `utils/okvis_config.py`).
   - Lenses whose rational distortion model follows a fisheye curve are refitted as equidistant, because OKVIS cannot undistort the rational model at wide angles.
   - Ordinary lenses keep the 8-coefficient radial-tangential model.
   - When the calibration has no camera-to-IMU transform, the app runs vision-only and logs a warning.
2. The pipeline streams `CAM_B` and `CAM_C` as synchronised GRAY8 frames and the IMU at 200 Hz.
3. The `OkvisSlam` host node (`utils/slam_node.py`) writes them to `okvis_live` over its standard input and reads poses, re-optimised past states and landmarks back (`utils/okvis_process.py` describes the record format).
4. The host node turns the results into Visualizer messages:
   - the image;
   - the status text as `ImgAnnotations`;
   - the trajectory and landmarks as `PointCloudData`, in mm, with the OKVIS gravity-aligned world rotated so that up is `-y`.

## Credits and licences

The SLAM is [OKVIS2-X](https://github.com/ethz-mrl/OKVIS2-X) by the Smart Robotics Lab, Imperial College London, and the Mobile Robotics Lab, TUM and ETH Zurich, under the BSD 3-Clause licence. Its licence is copied to `okvis/bundle/LICENSE.OKVIS2-X` and ships in the app.

`okvis/okvis2_template.yaml` is derived from OKVIS2-X's `config/hilti22/okvis2.yaml`. `okvis/patches/` modifies OKVIS2-X and its BRISK submodule.

The example was extracted from the OAK 4 FFC drone kit SLAM work by Cenek Albl.
