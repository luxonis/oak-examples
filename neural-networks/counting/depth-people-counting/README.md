# Depth people counting

This example demonstrates how to count people crossing a virtual line using depth frames captured along a passageway.
The counter tracks the largest disparity blob inside a region of interest. It uses no RGB recognition model and works best when one person passes at a time.

## Demo

[![Depth people counting](media/depth-people-counting.gif)](media/depth-people-counting.gif)

## Usage

Running this example requires a **Luxonis device** connected to your computer. Refer to the [documentation](https://docs.luxonis.com/software-v3/) to setup your device if you haven't done it already.

You can run the example fully on device ([`STANDALONE` mode](#standalone-mode-rvc4-only)) or using your computer as host ([`PERIPHERAL` mode](#peripheral-mode)).

Here is a list of all available parameters:

```
-d DEVICE, --device DEVICE
                      Optional name, DeviceID or IP of the camera to connect to. (default: None)
-media MEDIA_PATH, --media_path MEDIA_PATH
                      Path to the directory containing the media files used by the application: `left.mp4`, `right.mp4`, `calib.json`. 
                      (default: live camera input).
-a AXIS, --axis AXIS
                      Axis for cumulative counting. Use x for up/down or y for left/right. (default: y)
-pos AXIS_POSITION, --axis_position AXIS_POSITION
                      Position of the axis (if 0.5, axis is placed in the middle of the frame). (default: 0.5)
--disparity_threshold DISPARITY_THRESHOLD
                      Keep normalized disparity above this value, from 0 to 254. (default: 40 for replay, 125 for live input)
```

The replay default is tuned for the [bundled recording](./recordings/demo). The detector scales disparity to 0–255. For a different installation, use `--disparity_threshold` to separate nearby people from the floor. Lower it if people pass without tracked dots, or raise it if background objects are tracked. Check the directions and totals against known crossings.

A track counts once, after its center moves from more than 2% of the frame on one side of the line to more than 2% on the other. The counter ignores lost tracks and small movements around the line.

The detection region, minimum area and opening kernel scale with the disparity resolution. Adjust the region in `main.py` for the passageway, using coordinates in the 640 × 400 input image.

### Creating Your Own Recordings

You can generate custom recordings using the `record.py` script (refer to [Holistic Record](https://docs.luxonis.com/software-v3/depthai/examples/record_replay/holistic_record/) for more information).

Run the following command to make the recording, specifying the output directory (default: `recordings/`) and the device IP address (default: first connected device):

```bash
python record.py --output <OUTPUT_PATH> --device <DEVICE_IP>
```

Running the script will generate:

- `calib.json` – Stores the camera calibration data.
- `recording.tar` – Contains the recorded video streams from the device.

To use the recording with the example:

- Extract the `.tar` file.
- Rename the following files:
  - `CameraCAM_B.mp4` → `left.mp4`
  - `CameraCAM_C.mp4` → `right.mp4`
- Place `calib.json`, `left.mp4`, and `right.mp4` in the same directory.
- Provide the path to this directory as the `--media_path` argument when running the example.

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
python3 main.py --media_path recordings/demo
```

This will run the example with default arguments on the provided demo recording it's tuned for.

```bash
python3 main.py -d <DEVICE_IP> -a y -pos 0.75
```

This will run the example on the depth stream from device with the provided device IP, and the cumulative counting axis positioned along the *y* axis at 75% of the frame.

## Standalone Mode (RVC4 only)

Running the example in the standalone mode, app runs entirely on the device.
To run the example in this mode, first install the `oakctl` tool using the installation instructions [here](https://docs.luxonis.com/software-v3/oak-apps/oakctl).

The app can then be run with:

```bash
oakctl connect <DEVICE_IP>
oakctl app run .
```

This will run the example with default argument values. If you want to change these values you need to edit the `oakapp.toml` file (refer [here](https://docs.luxonis.com/software-v3/oak-apps/configuration/) for more information about this configuration file).
