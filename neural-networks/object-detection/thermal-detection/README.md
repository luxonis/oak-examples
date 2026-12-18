# Thermal Person Detection

The [Thermal Person Detection](https://models.luxonis.com/luxonis/thermal-person-detection/b1d7a62f-7020-469c-8fa9-a6d1ff3499b2) model detects people in thermal images. Luxonis trained this YOLOv6 Nano model on synthetic images, the [FLIR](https://www.flir.eu/oem/adas/adas-dataset-form/) dataset and smaller datasets from [Roboflow](https://universe.roboflow.com/search?q=class%3Athermal+camera).

## Demo

![Person detected in a thermal image](media/thermal_person.gif)

## Usage

Connect an [OAK Thermal](https://docs.luxonis.com/hardware/products/OAK%20Thermal) to your computer for live input. To replay a thermal recording, connect an RVC2 or RVC4 device and pass the video path with `--media_path`. Both modes run in [peripheral mode](#peripheral-mode).

```
-m MODEL, --model MODEL
                      HubAI model reference. (default: luxonis/thermal-person-detection:256x192)
-d DEVICE, --device DEVICE
                      Optional name, DeviceID or IP of the camera to connect to. (default: None)
-fps FPS_LIMIT, --fps_limit FPS_LIMIT
                      Maximum camera or replay frame rate. The default is 20 fps.
-media MEDIA_PATH, --media_path MEDIA_PATH
                      Path to a thermal video. Omit this option to use the live camera.
```

## Peripheral Mode

### Installation

You need to first prepare a **Python 3.12** environment (recommended) with the following packages installed:

- [DepthAI](https://pypi.org/project/depthai/),
- [DepthAI Nodes](https://pypi.org/project/depthai-nodes/).

You can simply install them by running:

```bash
pip install -r requirements.txt
```

### Examples

For live input, run

```bash
python3 main.py
```

To replay a recording at 10 fps, run

```bash
python3 main.py --media_path path/to/thermal.mp4 --fps_limit 10
```
