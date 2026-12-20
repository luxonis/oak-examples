# People tracker

The tracker uses [SCRFD Person detection](https://models.luxonis.com/luxonis/scrfd-person-detection/c3830468-3178-4de6-bc09-0543bbe28b1c) to count people moving up, down, left or right in the video.

The counter compares the start and end positions of each track. It counts the direction with the largest displacement if that displacement exceeds `--threshold`. A movement ends when the tracker removes the ID or marks it lost for 11 consecutive updates. If the ID returns, the counter starts measuring from its new position.

## Demo

![example](media/example.gif)

## Usage

Running this example requires a **Luxonis device** connected to your computer. Refer to the [documentation](https://docs.luxonis.com/software-v3/) to setup your device if you haven't done it already.

You can run the example fully on device ([`STANDALONE` mode](#standalone-mode-rvc4-only)) or using your computer as host ([`PERIPHERAL` mode](#peripheral-mode)).

Run `python3 main.py --help` to see the available options.

```text
usage: main.py [-h] [-d DEVICE] [-fps FPS_LIMIT] [-media MEDIA_PATH]
               [-t THRESHOLD]

options:
  -h, --help            show this help message and exit
  -d DEVICE, --device DEVICE
                        Camera name, device ID or IP address.
  -fps FPS_LIMIT, --fps_limit FPS_LIMIT
                        Frame rate limit in fps. Defaults to 10 on RVC2 and 30
                        on RVC4.
  -media MEDIA_PATH, --media_path MEDIA_PATH
                        Video file to replay instead of live camera input.
  -t THRESHOLD, --threshold THRESHOLD
                        Minimum movement as a fraction of frame width or
                        height (default: 0.25).
```

## Peripheral Mode

On RVC2, the camera runs the detector and the host parses the results and tracks people. This avoids sending detections back to the camera for each frame. RVC4 runs the tracker on the device.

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

This will run the People Tracker example with the default device and camera input.

```bash
python3 main.py --media <PATH_TO_VIDEO>
```

This will run the People Tracker example with the default device and the video file.

## Standalone Mode (RVC4 only)

Running the example in the standalone mode, app runs entirely on the device.
To run the example in this mode, first install the `oakctl` tool using the installation instructions [here](https://docs.luxonis.com/software-v3/oak-apps/oakctl).

The app can then be run with:

```bash
oakctl connect <DEVICE_IP>
oakctl app run .
```

This will run the example with default argument values. If you want to change these values you need to edit the `oakapp.toml` file (refer [here](https://docs.luxonis.com/software-v3/oak-apps/configuration/) for more information about this configuration file).
