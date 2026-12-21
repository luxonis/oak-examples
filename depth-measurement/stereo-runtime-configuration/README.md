# Stereo Runtime Configuration

Tune [StereoDepth](https://docs.luxonis.com/software-v3/depthai/depthai-components/nodes/stereo_depth/) and ImageFilters in the Visualizer. The **Depth** and **Filtered disparity** views show disparity before and after ImageFilters. Each view scales colors independently, so compare edges and motion.

## Demo

![example](media/example.png)

## Usage

Use a device with a color camera on `CAM_A` and a stereo pair on `CAM_B` and `CAM_C`. Select a device with `-d <name, ID or IP>` and set the frame rate with `-fps` (default 20).

| Key        | Action                                              |
| ---------- | --------------------------------------------------- |
| `k`        | Cycle the StereoDepth median kernel for both views  |
| `l`        | Toggle left-right check                             |
| `,` / `.`  | Decrease / increase the confidence threshold        |
| `1` to `4` | Select a filter row in the color preview            |
| `f`        | Cycle the selected filter's settings, including off |
| `[` / `]`  | Move the filter earlier / later in the chain        |
| `q`        | Quit                                                |

Changing a filter setting or the order clears temporal history.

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
