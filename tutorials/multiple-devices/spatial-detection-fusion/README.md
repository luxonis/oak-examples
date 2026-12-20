# Spatial detection fusion

This example combines 3D detections from two or more calibrated OAK cameras in a single bird's-eye view.

## Demo

The following GIF shows bird's-eye view of fused detections of label `person` from three cameras.

![demo](https://github.com/user-attachments/assets/6f92dc14-ebda-4bd1-a57e-cf5f1b24ea17)

## Usage

Calibrate at least two cameras with [multi-device-calibration](../multi-device-calibration). Run `python main.py -o ../spatial-detection-fusion/calibration.json` in that example to save the file next to this example's `main.py`. If you save it elsewhere, pass its path with `--calibration`.

Keep the cameras in place after calibration. If you move one, calibrate the cameras again.

The program prints the connected camera sockets for each device before starting the pipeline. Below is an example output:

```
=== Connected to device: 2727018817
    >>> Cameras: ['CAM_A', 'CAM_B', 'CAM_C']
=== Connected to device: 3121428587
    >>> Cameras: ['CAM_A', 'CAM_B', 'CAM_C']
Pipeline started.
Using 2 devices.
```

Running this example requires at least two calibrated, stereo-capable **Luxonis devices** connected to your computer. Refer to the [documentation](https://docs.luxonis.com/software-v3/) to setup your device if you haven't done it already.

You can run the example using your computer as host ([`PERIPHERAL` mode](#peripheral-mode)).

Run `python3 main.py --help` to see the available options.

```text
usage: main.py [-h] [-c CALIBRATION] [-d DEVICES [DEVICES ...]]
               [--fps_limit FPS_LIMIT]

Combine 3D detections from calibrated cameras in a bird's-eye view.

options:
  -h, --help            show this help message and exit
  -c CALIBRATION, --calibration CALIBRATION
                        Calibration file. Defaults to calibration.json next to
                        main.py.
  -d DEVICES [DEVICES ...], --devices DEVICES [DEVICES ...]
                        Device IDs or IP addresses. Defaults to all calibrated
                        devices.
  --fps_limit FPS_LIMIT
                        Frame rate limit in fps (default: 30).
```

### Peripheral Mode

Running in peripheral mode requires a host computer and there will be communication between device and host which could affect the overall speed of the app.
You can find more information about the supported devices and the set up instructions in our [Documentation](https://rvc4.docs.luxonis.com/hardware).
Moreover, you need to prepare a **Python 3.12** environment (recommended) with the following packages installed:

- [DepthAI](https://pypi.org/project/depthai/)
- [DepthAI Nodes](https://pypi.org/project/depthai-nodes/)
- [NumPy](https://pypi.org/project/numpy/)
- [SciPy](https://pypi.org/project/scipy/)

You can simply install them by running:

```bash
pip install -r requirements.txt
```

### How it works

One `dai.Pipeline` runs across all devices. Each camera reports `SpatialImgDetections` in its own coordinates. The pipeline loads the shared calibration with `pipeline.setMultiDeviceCalibration`. A host `Sync` node groups messages by timestamp.

`FusionManager` uses `SpatialImgDetections.transformTo` to express all positions in the first camera's coordinates. It processes one camera at a time. A detection can join a group only if its label matches and its distance from the group center is less than `DISTANCE_THRESHOLD_M`, which defaults to 0.5 m.

Each camera can contribute only one detection per group. Unmatched detections start new groups, so two nearby objects in the same image stay separate. When several matches are possible, camera order can affect the result.

`BirdsEyeView` draws the scene from above, with the first camera facing up and the X axis pointing right.

The first device should be mounted roughly level, because the bird's-eye view looks along its vertical axis. Settings are in [`utils/config.py`](utils/config.py).

### Examples

```bash
python main.py
```

This will run the demo with every device listed in the default calibration file.

```bash
python main.py --calibration /path/to/calibration.json
```

This will use the devices and poses from another calibration file.

```bash
python main.py --devices 192.168.1.10 192.168.1.11
```

This will use only the named devices; they must be part of the calibration. The first one defines the bird's-eye view.

```bash
python main.py --fps_limit 15
```

This will run the demo with an FPS limit of 15 for all cameras.
