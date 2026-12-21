# Host-side WLS filtering

Compare **Disparity**, **WLS Colored Disparity** and **ImageFilters Disparity** in the Visualizer. All three views use the same frame and color scale. Black marks invalid pixels.

WLS uses the rectified right image to guide smoothing. The ImageFilters chain stays fixed while you tune WLS.

## Demo

<img width="1239" alt="Screenshot 2025-05-02 at 13 46 15" src="https://github.com/user-attachments/assets/57f2f66e-a0a3-44b3-bb88-a2ae4a8c6e93" />

## Usage

Use a calibrated stereo pair on `CAM_B` and `CAM_C`. Select a device with `-d <name, ID or IP>`.

| Key       | Action                                                       |
| --------- | ------------------------------------------------------------ |
| `l` / `L` | Decrease / increase lambda (smoothing strength)              |
| `s` / `S` | Decrease / increase sigma (sensitivity to color differences) |
| `q`       | Quit                                                         |

**WLS Raw Depth** shows a preview. For depth in millimeters, use the second return value of [Filter.filter](utils/host_wls_filter.py) before colorization.

## Peripheral Mode

We recommend Python 3.12.

```bash
pip install -r requirements.txt
python3 main.py
```

## Standalone Mode (RVC4 only)

Install [oakctl](https://docs.luxonis.com/software-v3/oak-apps/oakctl), then run these commands in the example directory.

```bash
oakctl connect <DEVICE_IP>
oakctl app run .
```

Set standalone arguments in [oakapp.toml](oakapp.toml).
