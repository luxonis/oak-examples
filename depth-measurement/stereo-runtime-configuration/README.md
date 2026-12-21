# Stereo Runtime Configuration

Use the keyboard to tune [StereoDepth](https://docs.luxonis.com/software-v3/depthai/depthai-components/nodes/stereo_depth/) and ImageFilters while the camera streams. The Visualizer shows disparity before (**Depth**) and after (**Filtered disparity**) the ImageFilters chain. Each view scales colors independently.

## Demo

![example](media/example.png)

## Usage

Running this example requires a **Luxonis device** connected to your computer. Refer to the [documentation](https://docs.luxonis.com/software-v3/) to setup your device if you haven't done it already.

You can run the example fully on device ([`STANDALONE` mode](#standalone-mode-rvc4-only)) or using your computer as host ([`PERIPHERAL` mode](#peripheral-mode)).

Here is a list of all available parameters:

```
-d DEVICE, --device DEVICE
                    Optional name, DeviceID or IP of the camera to connect to. (default: None)
-fps FPS_LIMIT, --fps_limit FPS_LIMIT
                    FPS limit. (default: 20)
```

StereoDepth settings affect both views. The ImageFilters controls affect only **Filtered disparity**.

| Key       | Description                          |
| --------- | ------------------------------------ |
| `k`       | Cycle the StereoDepth median filter  |
| `l`       | Enable/disable left-right check      |
| `.`       | Increase confidence threshold        |
| `,`       | Decrease confidence threshold        |
| `1`–`4`   | Select a filter in the color preview |
| `f`       | Cycle filter settings, including off |
| `[` / `]` | Move the filter earlier or later     |

Changing the filter order or a filter setting clears temporal history.

## Peripheral Mode

### Installation

You need to first prepare a **Python 3.12** environment (recommended) with the following packages installed:

- [DepthAI](https://pypi.org/project/depthai/),
- [DepthAI Nodes](https://pypi.org/project/depthai-nodes/).

You can simply install them by running:

```bash
pip install -r requirements.txt
```

Running in peripheral mode requires a host computer and there will be communication between device and host which could affect the overall speed of the app. Below are some examples of how to run the example.

### Examples

```bash
python3 main.py
```

This will run the example with the default device and camera input.

```bash
python3 main.py -fps 10
```

This will run the example with the default device and camera input at 10 FPS.

## Standalone Mode (RVC4 only)

Running the example in the standalone mode, app runs entirely on the device.
To run the example in this mode, first install the `oakctl` tool using the installation instructions [here](https://docs.luxonis.com/software-v3/oak-apps/oakctl).

The app can then be run with:

```bash
oakctl connect <DEVICE_IP>
oakctl app run .
```

This will run the example with default argument values. If you want to change these values you need to edit the `oakapp.toml` file (refer [here](https://docs.luxonis.com/software-v3/oak-apps/configuration/) for more information about this configuration file).
