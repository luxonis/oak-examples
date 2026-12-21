# Stereo Runtime Configuration

Tune [StereoDepth](https://docs.luxonis.com/software-v3/depthai/depthai-components/nodes/stereo_depth/) while the camera streams. Compare the stereo disparity in **Depth** with **Filtered disparity** after a second, adjustable ImageFilters chain. The color preview shows the current settings.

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

To change the stereo depth settings, use the following keys:

| Key | Description                         |
| --- | ----------------------------------- |
| `k` | Cycle the StereoDepth median kernel |
| `l` | Enable/disable left-right check     |
| `.` | Increase confidence threshold       |
| `,` | Decrease confidence threshold       |

### Tune the ImageFilters chain

Select a row in the color overlay with **1–4**. Press **f** to cycle its setting, including off. Use **\[** or **\]** to move the selected filter earlier or later. Each edit starts a new chain and clears temporal history.

| Filter   | Settings                   | What to look for                                            |
| -------- | -------------------------- | ----------------------------------------------------------- |
| Speckle  | 50 pixels, 150 pixels, off | Small isolated regions disappear                            |
| Temporal | Alpha 0.7, 0.3, off        | Lower alpha smooths more across frames and can leave trails |
| Spatial  | 1 pass, 2 passes, off      | Smoother surfaces near depth edges                          |
| Median   | 3×3, 5×5, off              | Larger kernels remove more isolated noise and fine detail   |

Start with a stationary object in front of a wall. Move it sideways and watch the boundary. Turn off all four filters to check that the two disparity views match. The **k** key still controls the upstream stereo median filter, which affects both views. The previews use separate percentile-based color scales, so compare edges and motion rather than exact colors.

ImageFilters runs on the host CPU in peripheral mode and the camera CPU in standalone mode.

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
