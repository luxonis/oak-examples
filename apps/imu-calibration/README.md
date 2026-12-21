# IMU Calibration

Guided IMU calibration for OAK devices in two steps:

1. **Six still poses** (the poses of the [Intel RealSense D435i IMU calibration](https://www.realsenseai.com/wp-content/uploads/2019/07/Intel_RealSense_Depth_D435i_IMU_Calibration.pdf)) calibrate the accelerometer and the gyroscope.
2. **A target recording**: the camera films a target (an AprilGrid or one of the depthai `calibrate.py` ChArUco boards) on a monitor or printed, while you tilt and shift the device for about a minute. This measures how the IMU sits relative to the camera.

The app previews the result on live data next to the calibration stored on the device, and flashes it to the device EEPROM only after you confirm.

The target recording is what makes the result correct for any device. The poses only line the camera up with gravity when the enclosure is a flat box with the camera square inside it; a camera mounted at an angle, a rounded enclosure, or an IMU on another board gave a wrong rotation before. The recording measures the rotation directly, to a fraction of a degree, whatever the enclosure.

It computes and flashes:

- **IMU -> camera rotation and translation** (`imuExtrinsics`) from the target recording. The camera-IMU time shift is measured too, but only shown and saved in the report: the EEPROM has no field for it. The translation measured there is stored as `translation`; the board design from [depthai-boards](https://github.com/luxonis/depthai-boards) stays in `specTranslation` when there is one.
- **Accelerometer `[Q|b]`**: per-axis scale and bias, fitted so that gravity has the same magnitude (9.81 m/s²) in every pose. The poses do not have to be exactly axis-aligned or match the camera axes.
- **Gyroscope `[I|b]`**: static bias.

DepthAI applies the stored values as `calibrated = Q @ (R @ raw) + b`.

The recording is solved in Python ([utils/camera_imu.py](utils/camera_imu.py)): the device pose is a B-spline in time, fitted to the target corners and the IMU samples together ([Kalibr](https://github.com/ethz-asl/kalibr)'s method, ported from Luxonis Dynamic Calibration). On simulated recordings it agrees with the C++ implementation to 0.002 deg, 0.1 mm and 0.004 ms.

## Flow

The header shows the step.

1. **Poses.** Place the device as shown in the photo and press **Capture**; it must stay still for 4 s. A capture is rejected when the device moved or the pose repeats an earlier one. **Back** redoes the previous pose.
2. **Target.** Pick the target: the AprilGrid, or a ChArUco board from depthai `calibrate.py` (the printed 11x8 board, or the monitor board for your screen size). It is displayed directly in the main area on a white background (or press **Open target** for a separate full-screen window / printed board). Measure the outer edge of one black tag (AprilGrid) or one black square (ChArUco) with a ruler and enter it; the size is remembered per target. Use the live camera preview in the top-right sidebar to hold the device 0.5-1 m from the target until the card says "Target in view", then press **Start recording** and follow the list: hold still for 2 s, tilt it around all three axes and shift it in all directions for about a minute with the target always in view, briskly but smoothly, and hold still for 2 s. Recording stops automatically after 64 s (or press **Stop early**). The result appears after a few seconds. **Calibrate again** solves the same recording with another size; **Record again** starts a new recording.
3. **Flash.** Check the result: the target error should be well below 1 px and the IMU position plausible (the board design is shown next to it). Flashing is disabled when a check fails. Press **Flash**. The previous EEPROM calibration is backed up to a JSON file first; flashing only replaces the user calibration and the factory calibration stays on the device. After flashing, the stored and new curves in the charts coincide, and in the **3D view** the stored IMU frame moves to where the new one was.

Every finished calibration is saved as `imu_calibration_<timestamp>.json` in the output directory, and the recording (target corners and IMU samples) as `imu_recording_<timestamp>.npz`. To solve a recording again on a computer, for example with another tag size: `python3 -m utils.camera_imu imu_recording_<timestamp>.npz <tag size in cm>`.

## User Interface

- **Top right: steps and view.** Poses, Target and Flash show where you are. **Live** and **3D view** switch the main area.
- **Main area: live data.** The live camera next to the pose guide (instructions and photo) with accelerometer and gyroscope charts during poses, the calibration target pattern during the target step (with the live camera preview pinned at the top right), and the camera with the charts on the result. After the result, the charts show the **stored** calibration (dashed) and the **new** one (solid) on the same samples.
- **3D view.** The camera and IMU coordinate frames from the calibration stored on the device (x red, y green, z blue), in the frame of the recording camera, with the distance to each IMU. The new IMU frame is drawn dashed until it is flashed. Drag to turn, shift-drag to move, scroll to zoom; Reset, Top, Front and Side set the view.
- **Right: one card per task.** The current pose; the target (target choice, size, Start recording / Stop early, a timer and the motion to make); Flash (result, the Flash button and the values to flash); the live check (mean `|g|` and gyroscope of the last second, stored next to new); chart switches; and the device with its stored calibration.

## Usage

Running this example requires a **Luxonis device with an IMU** connected to your computer. Refer to the [documentation](https://docs.luxonis.com/software-v3/) to setup your device if you haven't done it already.

You can run the example fully on device ([`STANDALONE` mode](#standalone-mode-rvc4-only)) or using your computer as host ([`PERIPHERAL` mode](#peripheral-mode-rvc2-or-rvc4)).

Here is a list of all available parameters:

```
-d DEVICE, --device DEVICE
                      Optional name, DeviceID or IP of the camera to connect to. (default: None)
--board-config BOARD_CONFIG
                      Local depthai-boards board JSON (e.g. boards/OAK-D-PRO.json). By default it is looked up on GitHub. (default: None)
--camera CAMERA       Camera that records the target, e.g. CAM_B. The IMU extrinsics are stored against it. By default
                      the left or right camera when it has fixed focus, else the camera the board design names. (default: None)
--capture-seconds CAPTURE_SECONDS
                      Capture duration per pose. (default: 4.0)
--output-dir OUTPUT_DIR
                      Directory for calibration reports and EEPROM backups. (default: imu_calibration_output, or $OAKAGENT_STORAGE_APP/imu_calibration_output in standalone mode)
--no-frontend         Use a separate frontend server. (default: False)
--frontend-dir FRONTEND_DIR
                      Directory containing the built frontend index.html. (default: None)
```

The board config is looked up by the product and board name stored in the device EEPROM. It names the camera the IMU extrinsics refer to and gives the design rotation and translation shown next to the result. If the lookup fails (no network, unknown board), the app uses the camera stored in EEPROM and shows no design values. Pass `--board-config` to use a local depthai-boards checkout instead.

By default the app records with the fixed-focus left (`CAM_B`) or right (`CAM_C`) camera when one is connected and linked in EEPROM, avoiding rolling-shutter skew and autofocus lens drift. If an autofocus camera is used (either as fallback or via `--camera`), its manual focus is locked to the calibrated lens position from EEPROM so the stored intrinsics remain valid.

## Peripheral Mode (RVC2 or RVC4)

Requires Python 3.10+ and Node.js 22+.

From this example directory:

```bash
python3 -m pip install -r requirements.txt
cd frontend
npm ci
npm run build
cd ..
python3 main.py
```

Open http://localhost:8082 on the host computer. Python runs the backend and serves `frontend/dist` automatically; streams and controls use port 8765. Rebuild with `npm run build` in `frontend/` after frontend changes.

To use a specific device and a local board config instead of downloading depthai-boards:

```bash
python3 main.py -d <DEVICE_ID_OR_IP> --board-config ~/depthai-boards/boards/OAK-D-PRO.json
```

## Standalone Mode (RVC4 only)

Running the example in the standalone mode, app runs entirely on the device.
To run the example in this mode, first install the `oakctl` tool using the installation instructions [here](https://docs.luxonis.com/software-v3/oak-apps/oakctl).

The app can then be run with:

```bash
oakctl connect <DEVICE_IP>
oakctl app run .
```

Once the app is built and running, open `https://<OAK4_IP>:9000/` in your browser (the exact URL is shown in the terminal output).

The frontend is built inside the app container. This will run the example with default argument values. If you want to change these values you need to edit the `oakapp.toml` file (refer [here](https://docs.luxonis.com/software-v3/oak-apps/configuration/) for more information about this configuration file).

In standalone mode the reports and EEPROM backups go to the app's persistent storage (`$OAKAGENT_STORAGE_APP/imu_calibration_output`), which survives app restarts and updates. The full path is shown after flashing; open a shell in the app with `oakctl app exec <app-id> -i /bin/bash` to read them.
