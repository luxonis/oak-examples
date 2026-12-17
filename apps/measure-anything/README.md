# Measure anything with an OAK4

This app automatically segments objects from a point cloud and measures their length, width, and height without a neural-network object detector. Calibrate the supporting surface, view tracked objects over RGB video, and inspect saved measurements as interactive 3D point clouds.

Works best with larger, box-like objects that are separated, fully visible, and well lit on a fixed, flat support surface. The app requires an OAK4 with RGB, a stereo camera pair, and an accelerometer. Single-camera devices and RVC2 are not supported. The IR dot projector is enabled at full intensity when the device has one.

## Demo

![Support-plane calibration and RGB preview overlays](media/demo.gif)

## Architecture

```mermaid
flowchart LR
    UI["Frontend<br/>Calibration, Measurements, Configuration"]

    subgraph Capture["OAK4 capture"]
        RGB["RGB camera<br/>2000 × 1500 · 2/12 FPS"]
        Target["Undistorted RGB branch<br/>768 × 480"]
        Stereo["Stereo cameras<br/>1280 × 800 · 2/12 FPS"]
        IMU["Accelerometer"]
        Depth["Depth<br/>SDK default algorithm and configuration"]
        Align["ImageAlign<br/>RGB-aligned depth"]
        Cloud["Organized point cloud<br/>RGB camera coordinates · millimeters"]
        Encoder["H.264 encoder"]
        RGB --> Target
        Stereo --> Depth
        Depth --> Align
        Target --> Align
        Align --> Cloud
    end

    subgraph Backend["Backend on OAK4 or host"]
        Scene["Synchronized scene<br/>RGB, stereo, RGB-aligned depth, cloud"]
        Calibration["Support-plane calibration and verification"]
        Controller["Measurement controller<br/>Scene admission, tracking, result pairing"]
        Detector["Automatic object segmentation<br/>MeasureAnythingDetector"]
        Dimensioner["Cuboid fitting<br/>MeasureAnythingDimensioner"]
        Preview["RGB overlays and native annotations"]
        Storage["Background snapshot writer<br/>SQLite · latest 20 measurements"]
    end

    RGB --> Scene
    Stereo --> Scene
    Align --> Scene
    Cloud --> Scene
    Scene --> Controller
    Controller -->|"Cloud and transformed gravity"| Calibration
    IMU --> Controller
    Calibration -->|"Candidates and verification"| Controller
    UI -->|"Calibrate and select a plane"| Controller
    Controller -->|"Scene and selected plane"| Detector
    Detector --> Dimensioner
    Detector --> Controller
    Dimensioner --> Controller
    Controller --> Preview
    Preview --> Encoder
    Encoder -->|"Color stream"| UI
    Preview -->|"Object annotations"| UI
    Controller --> Storage
    Storage -->|"Saved snapshots"| UI
    UI -->|"Inspect, update, choose overlays"| Controller
```

Object segmentation and dimensioning use the selected support plane and the scene's point cloud. They do not use a neural-network object detector. Stereo depth uses the unified `Depth` node's defaults, which can include neural depth inference.

ImageAlign supplies RGB-aligned depth directly to PointCloud.

The **Processing** section reports capture and measurement rates separately. Capture defaults to 12 FPS in standalone mode and 2 FPS in peripheral mode. Measurement throughput depends on the scene and the backend CPU.

## Usage

Run the app in standalone mode on the OAK4. Keep the camera fixed while measuring and leave an uncluttered view of the support surface.

### Calibrate the support plane

1. Open **Calibration** and click **Find support planes**.
2. Inspect the candidate previews. Green pixels mark each candidate surface.
3. Select the supporting table or floor rather than an object's top.
4. Click **Use this support plane**.
5. Keep separated objects fully in view. Confirmed objects receive tracking IDs and dimensions in millimeters over the RGB stream.

An object must appear in 10 consecutive processed frames before its box appears or its measurement is saved. Unknown heights appear as `?`. Failed frames show an explanation without moving the tabs.

Recalibrate after moving the camera or changing the support surface. The app verifies the selected plane every five seconds. If verification fails, measurement pauses and the frontend returns to **Calibration**.

### Inspect and update saved measurements

Open **Measurements** and click an object's card to view its RGB thumbnail, segmented point cloud, fitted cuboid, and saved metadata. The camera-to-cuboid-center distance is the straight-line distance from the RGB camera's optical center. Drag to orbit, right-drag to pan, scroll to zoom, or click **Reset view**.

Click **Update Measurement** to replace the saved snapshot with a fresh observation of the same tracking ID. Temporary tracking loss keeps a pending update through the two-second tracking grace period. After a track expires, recalibration, or an app restart, the object needs a new tracking ID. The app does not recognize physical objects across restarts.

History retains the latest 20 saved measurements and survives app restarts. In standalone mode, the database is stored in `OAKAGENT_STORAGE_APP/measure-anything.sqlite3`. In peripheral mode, it defaults to `data/measure-anything.sqlite3` in this example directory. Use `MEASURE_ANYTHING_STORAGE_DIR` to change the database directory. The `--storage` option takes precedence and sets the full database path.

A failed first save retries automatically while its track remains active. If updating an existing record fails, click **Update Measurement** again. Records saved before thumbnail support show **No preview** until updated.

### Choose RGB overlays

Open **Configuration** to select an overlay. **Colorized depth over RGB** blends depth colors at 50% opacity. Invalid depth stays transparent. **Show selected support plane** highlights the selected surface in green after calibration. Enabling either overlay switches the other off; both default off.

## Peripheral Mode (RVC4)

Run the backend on your computer with an OAK4 connected. From this example directory, install the Python requirements in a Python 3.12 environment and build the frontend with Node.js 24:

```bash
python3 -m pip install -r backend/requirements.txt
cd frontend
npm ci
npm run build
cd ..
python3 backend/src/main.py
```

Open http://localhost:8082. The backend serves `frontend/dist`; streams and controls connect to port 8765. Rebuild the frontend after changing it. Peripheral capture defaults to 2 FPS because higher rates can overwhelm the host link for this app's RGB, stereo, and point-cloud streams. Use `--device <MXID-or-IP>` to select a device, `--frontend-dir <path>` to use another build, or `--no-frontend` when serving the frontend separately. `--fps` and `--log-level` also work in either mode.

## Standalone Mode (RVC4 only)

Install [oakctl](https://docs.luxonis.com/software-v3/oak-apps/oakctl), select the OAK4, and run the app from this directory.

```bash
oakctl connect <OAK4-IP>
oakctl app run .
```

The OAK App base image serves the frontend. The backend does not start a second frontend server in standalone mode.

## Capture and processing

The host runs one detector inline by default. Standalone mode runs three persistent detector processes. Use one to four workers. Each spawned worker needs 15 MiB of shared memory plus memory for its calculations. Leave at least 4 MiB of additional shared memory available.

The controller keeps only the newest waiting scene when all workers are busy. It joins detection and measurement results in source order before updating tracks, previews and saved measurements. Recalibration discards pending observations from the previous plane.

Command-line options override environment variables in both modes.

| Option        | Environment variable         | Values                                                               |
| ------------- | ---------------------------- | -------------------------------------------------------------------- |
| `--fps`       | `MEASURE_ANYTHING_FPS`       | Above 0 and at most 30. Defaults to 2 on the host and 12 standalone. |
| `--workers`   | `MEASURE_ANYTHING_WORKERS`   | 1 runs inline. 2 to 4 use separate processes.                        |
| `--log-level` | `MEASURE_ANYTHING_LOG_LEVEL` | DEBUG, INFO, WARNING or ERROR. Defaults to INFO.                     |

To override the standalone default and capture at 10 FPS with debug logs, run the following command.

```bash
oakctl app run . --env MEASURE_ANYTHING_FPS=10 --env MEASURE_ANYTHING_WORKERS=3 --env MEASURE_ANYTHING_LOG_LEVEL=DEBUG
```

## Diagnostics

Tracking requires ten consecutive observations. A track expires after a gap longer than two seconds. At 0.25 FPS, consecutive captures are four seconds apart, so a stationary object cannot reach confirmation at that cadence. Leave headroom above 0.5 FPS for processing delays and dropped frames.

The `getMeasurementState` service returns the latest completed benchmark window per node in `benchmarks`. Each window reports message and failure counts, FPS, and mean source-to-output latency in milliseconds with its sample count. Each host `BenchmarkIn` measures from the point cloud’s host-clock timestamp carried by the output to receipt at the host sink. This includes queueing and processing up to that sink. Preview rendering, display and storage are outside this interval. SDK reports may sample fewer messages than the output count. A missing latency means no report arrived in that window.

INFO logs report startup and operational changes. DEBUG logs include periodic measurement benchmarks and successful support-plane verification details. A rejected plane remains visible as a warning. The published topics are **Color stream** and **Object annotations**. Depth remains internal.

Inspect the running app with:

```bash
oakctl inspect topics --device <OAK4-IP>
```

### Holistic replay

Place a matching holistic recording at a path available inside the app container, then set `DEPTHAI_REPLAY` when starting the app. The recording must contain RGB, both stereo cameras, IMU data, and calibration.

```bash
oakctl app run . --env DEPTHAI_REPLAY=/app-storage/app/replay.tar
```

When replaying a recording from another camera, the app loads its recorded calibration and camera reference for point-cloud generation. Keep replay checks bounded to the first recording cycle. DepthAI can drift the camera timestamps independently across loops, which can stall synchronized processing. Restart the app to repeat a bounded check.
