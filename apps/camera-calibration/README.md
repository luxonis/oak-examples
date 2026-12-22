# Camera Calibration

Guided multi-camera intrinsics and extrinsics calibration for OAK devices (RVC2 and RVC4), porting `depthai/calibrate.py` to an interactive web UI with coverage guidance, autofocus focus-settle locking, screen-target mode, rectified stereo verification, and 3D rig inspection.

## Flow

The header shows the current step (`1 Setup` -> `2 Capture` -> `3 Process` -> `4 Results`) and lets you switch the main area between **Live** and **3D view**.

1. **Setup**
   - **Board & Mode:** Auto-detects the device board config from [depthai-boards](https://github.com/luxonis/depthai-boards) (or falls back to the connected cameras). Every camera's enabled state, name, lens model (`perspective` / `fisheye`), extrinsics link, HFOV, spec translation, and lens position can be edited.
   - **Calibration mode:** Choose **Full (intrinsics + extrinsics)** or **Extrinsics only (reuse intrinsics)** to keep valid stored CBA / device EEPROM intrinsics fixed (useful for FFC setups).
   - **Autofocus check:** For any autofocus camera, aim at the target at working distance and press **Measure & lock focus**. The app triggers autofocus, monitors `getLensPosition()` until the lens settles, and locks manual focus at that position before capture.
   - **Calibration target:** For **Laptop / monitor screen**, choose a ChArUco board and click **Show target to measure**. Measure the edge of one black square with a ruler and enter its length in cm. The target uses the same layout in Setup and Capture, with live streams below. Keep the same screen, window size, and browser zoom. For **Printed / external board**, measure a square on the printed target.
   - **Saved datasets:** Reprocess any previously captured local dataset directly from Setup.

2. **Capture**
   - **Coverage-guided capture:** Live 12x12 coverage grid overlays on each camera stream highlight covered and target cells, tracking per-camera coverage, per-pair shared coverage, and board tilt angles (`frontal`, `left`, `right`, `up`, `down`).
   - **Auto & manual capture:** Auto-capture triggers a synchronized full-resolution capture whenever the board is still and adds novel coverage. **Capture now** and **Undo** are always available.
   - Every captured full-resolution set is saved locally under `<output-dir>/dataset_<timestamp>/` along with `sets.json` and `session_meta.json` for debugging and offline reprocessing.

3. **Process**
   - Detects full-resolution ChArUco corners, solves camera intrinsics (unless reused) and pairwise extrinsics, computes stereo rectification, compares against stored EEPROM calibration, and generates a rectified stereo preview.

4. **Results & Flash**
   - **Old vs. New metrics:** Per-camera reprojection RMS, cross-camera reprojection error, measured vs. spec baselines, and stereo epipolar error.
   - **Rectified stereo preview:** Side-by-side rectified pair with horizontal epipolar guide lines.
   - **Verify live depth:** Drag a region on the full-size stereo overlay. Read median depth and valid pixel coverage in the sidebar, or enter a known distance for comparison. The device's standard `StereoDepth` node computes disparity from previews rectified with the new calibration. Camera-only and depth-only views are also available.
   - **3D view:** Opens the new camera poses by default. Switch to the stored EEPROM rig or overlay both to compare poses and baselines.
   - **Save or flash** from Results or live depth verification. Dry run saves the calibration and EEPROM backup as JSON. Flash backs up EEPROM, writes the user calibration, and verifies the stereo flags, existing IMU calibration, and autofocus lens positions by reading EEPROM back.

## Usage

### Peripheral Mode (RVC2 or RVC4)

Requires Python 3.10+ and Node.js 22+.

```bash
python3 -m pip install -r requirements.txt
cd frontend
npm ci
npm run build
cd ..
python3 main.py
```

Open http://localhost:8082 in your browser. Streams and services run on port 8765.

Key CLI options:

```
-d DEVICE, --device DEVICE            Optional name, DeviceID or IP of the camera.
--board-config BOARD_CONFIG           Local depthai-boards board JSON (overrides auto-detect).
--boards-dir BOARDS_DIR               Local depthai-boards checkout directory.
--output-dir OUTPUT_DIR               Directory for saved datasets, reports, and EEPROM backups.
--capture-fps CAPTURE_FPS             Live preview FPS (default: 15 on RVC2, 20 on RVC4).
--intrinsics-file INTRINSICS_FILE     Optional DepthAI calibration JSON for extrinsics-only mode.
--replay-dataset REPLAY_DATASET       Replay an existing dataset directory through CaptureNode.
--dry-run                             Save backup and output JSON without writing to EEPROM.
```

### Offline Dataset Reprocessing (Debugging)

Reprocess any saved local dataset without connecting a camera:

```bash
python3 process_dataset.py camera_calibration_output/dataset_<timestamp>
python3 process_dataset.py camera_calibration_output/dataset_<timestamp> --square-cm 3.2
python3 process_dataset.py camera_calibration_output/dataset_<timestamp> --extrinsics-only --intrinsics-file calib.json
```

### Standalone Mode (RVC4 only)

```bash
oakctl connect <DEVICE_IP>
oakctl app run .
```

In standalone mode, datasets, reports, and EEPROM backups are written to `$OAKAGENT_STORAGE_APP/camera_calibration_output`.
