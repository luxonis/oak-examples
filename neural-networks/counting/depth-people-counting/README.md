# Depth people counting

The counter uses stereo depth to count people crossing a line. It tracks the largest shape in the selected region, so it works best when one person passes at a time. It does not use an RGB model.

## Demo

[![Depth people counting](media/depth-people-counting.gif)](media/depth-people-counting.gif)

## Usage

Running this example requires a **Luxonis device** connected to your computer. Refer to the [documentation](https://docs.luxonis.com/software-v3/) to setup your device if you haven't done it already.

You can run the example fully on device ([`STANDALONE` mode](#standalone-mode-rvc4-only)) or using your computer as host ([`PERIPHERAL` mode](#peripheral-mode)).

Run `python3 main.py --help` to see the available options.

```text
usage: main.py [-h] [-d DEVICE] [-media MEDIA_PATH] [-a {x,y}]
               [-pos AXIS_POSITION]
               [--disparity_threshold DISPARITY_THRESHOLD]

options:
  -h, --help            show this help message and exit
  -d DEVICE, --device DEVICE
                        Camera name, device ID or IP address. (default: None)
  -media MEDIA_PATH, --media_path MEDIA_PATH
                        Stereo recording folder containing left.mp4, right.mp4
                        and calib.json. (default: None)
  -a {x,y}, --axis {x,y}
                        Use x for up and down or y for left and right.
                        (default: y)
  -pos AXIS_POSITION, --axis_position AXIS_POSITION
                        Line position from 0 to 1, with 0.5 at the center.
                        (default: 0.5)
  --disparity_threshold DISPARITY_THRESHOLD
                        Disparity cutoff from 0 to 254. Defaults to 40 for
                        replay and 125 for live input.
```

Lower `--disparity_threshold` if people pass without a tracking dot. Raise it if the tracker follows the floor or other background objects.

The counter ignores a narrow band around the line to avoid counting small movements. For a vertical line, the band extends 2% of the frame width to each side. For a horizontal line, it uses 2% of the height. A track counts once when its center moves across the entire band.

Set the detection region in `main.py` using coordinates in the 640 × 400 input image. The detector scales the region, minimum box area and opening kernel to the disparity resolution.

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
