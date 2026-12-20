# Cumulative Object Counting

The counter records the first line crossing for each track ID. It uses [YOLOv6 Nano](https://models.luxonis.com/luxonis/yolov6-nano/face58c4-45ab-42a0-bafc-19f9fee8a034) by default. You can also supply another detector.

The example is inspired by / based on:

- [Tensorflow 2 Object Counting](https://github.com/TannerGilbert/Tensorflow-2-Object-Counting)
- [OpenCV People Counter](https://www.pyimagesearch.com/2018/08/13/opencv-people-counter/)
- [tensorflow_object_counting_api](https://github.com/ahmetozlu/tensorflow_object_counting_api)

## Demo

![cumulative object counting](media/cumulative-object-counting.gif)

## Usage

Running this example requires a **Luxonis device** connected to your computer. Refer to the [documentation](https://docs.luxonis.com/software-v3/) to setup your device if you haven't done it already.

You can run the example fully on device ([`STANDALONE` mode](#standalone-mode-rvc4-only)) or using your computer as host ([`PERIPHERAL` mode](#peripheral-mode)).
The Visualizer displays 1080p H.264 video with tracked boxes and counts. Raw detector boxes are hidden by default; use `--show_raw_detections` to display them. Inference uses the model's input resolution.

Run `python3 main.py --help` to see the available options.

```text
usage: main.py [-h] [-m MODEL] [-d DEVICE] [-fps FPS_LIMIT]
               [-media MEDIA_PATH] [-a {x,y}] [-roi ROI_POSITION]
               [--crossing_margin CROSSING_MARGIN]
               [--track_labels TRACK_LABELS [TRACK_LABELS ...]]
               [--show_raw_detections]

options:
  -h, --help            show this help message and exit
  -m MODEL, --model MODEL
                        HubAI detection model (default:
                        luxonis/yolov6-nano:r2-coco-512x288).
  -d DEVICE, --device DEVICE
                        Camera name, device ID or IP address.
  -fps FPS_LIMIT, --fps_limit FPS_LIMIT
                        Frame rate limit in fps. Defaults to 25.
  -media MEDIA_PATH, --media_path MEDIA_PATH
                        Video file to replay instead of live camera input.
  -a {x,y}, --axis {x,y}
                        Use x for up and down or y for left and right
                        (default: x).
  -roi ROI_POSITION, --roi_position ROI_POSITION
                        Line position from 0 to 1 (default: 0.5).
  --crossing_margin CROSSING_MARGIN
                        Normalized half-width of the crossing band (default:
                        0.02).
  --track_labels TRACK_LABELS [TRACK_LABELS ...]
                        Model class IDs to count. By default, count every
                        detected class.
  --show_raw_detections
                        Show raw detector boxes in the Visualizer alongside
                        tracked boxes.
```

## Counting behavior and model limits

The counter records a crossing when the same track ID moves across the entire `--crossing_margin` band. It remembers the last side while the track is `LOST` and forgets it on `REMOVED`. Use `--axis x` for up and down or `--axis y` for left and right.

With `--media_path`, the video loops and the totals keep growing. Each ID can count again on the next pass. The counter uses the frame count from OpenCV to detect each loop. If OpenCV cannot report a frame count, the counter logs a warning and keeps the crossing history across loops.

Reliable counts require a detector that recognizes the target and a track ID that persists across the line. Use `--model` to choose a suitable detector and `--track_labels` to filter its classes. Class filtering cannot recover missed detections or changed track IDs.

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

This will run the example with default arguments.

```bash
python3 main.py -d <DEVICE_IP>
```

This will run the cumulative object counting example with the provided device ip, camera input and default fps limit based on the device.

## Standalone Mode (RVC4 only)

Running the example in the standalone mode, app runs entirely on the device.
To run the example in this mode, first install the `oakctl` tool using the installation instructions [here](https://docs.luxonis.com/software-v3/oak-apps/oakctl).

The app can then be run with:

```bash
oakctl connect <DEVICE_IP>
oakctl app run .
```

This will run the example with default argument values. If you want to change these values you need to edit the `oakapp.toml` file (refer [here](https://docs.luxonis.com/software-v3/oak-apps/configuration/) for more information about this configuration file).
