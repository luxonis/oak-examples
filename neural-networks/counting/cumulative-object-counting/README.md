# Cumulative Object Counting

This DepthAI example counts each tracked object once, on its first crossing of a line. It reports up/down or left/right totals; later crossings by the same track ID do not count. It uses [YOLOv6 Nano](https://models.luxonis.com/luxonis/yolov6-nano/face58c4-45ab-42a0-bafc-19f9fee8a034) by default, or you can supply another detector.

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

Here is a list of all available parameters:

```
-m MODEL, --model MODEL
                      HubAI reference of the object detection model. (default: luxonis/yolov6-nano:r2-coco-512x288)
-d DEVICE, --device DEVICE
                      Optional name, DeviceID or IP of the camera to connect to. (default: None)
-fps FPS_LIMIT, --fps_limit FPS_LIMIT
                      FPS limit for the model runtime. (default: 25)
-media MEDIA_PATH, --media_path MEDIA_PATH
                      Path to the media file you aim to run the model on. If not set, the model will run on the camera input. (default: None)
-a AXIS, --axis AXIS
                      Axis for cumulative counting (either x or y). (default: x)
-roi ROI_POSITION, --roi_position ROI_POSITION
                      Position of the axis (if 0.5, axis is placed in the middle of the frame). (default: 0.5)
--crossing_margin CROSSING_MARGIN
                      Normalized half-width of the no-count band around the line. (default: 0.02)
--track_labels TRACK_LABELS [TRACK_LABELS ...]
                      Model class IDs to count. By default, count every detected class. (default: None)
--show_raw_detections
                      Show raw detector boxes alongside tracked boxes. (default: False)
```

## Counting behavior and model limits

A crossing requires the same track ID on opposite sides of the `--crossing_margin` band. `LOST` preserves its last side; `REMOVED` clears it. `--axis x` counts up/down and `--axis y` counts left/right.

With `--media_path`, the video loops. The counter keeps totals but clears each ID’s previous side and counted flag at the start of each pass. It uses the frame count reported by OpenCV, so use a file with accurate frame-count metadata. If the count is unavailable, the application logs a warning and keeps tracking continuously.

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
