# Default Application

Check all connected sensors in one application, with [YOLOv6 Nano](https://models.luxonis.com/luxonis/yolov6-nano/face58c4-45ab-42a0-bafc-19f9fee8a034) object detection and automatic depth on calibrated stereo devices.

The app discovers sensors at startup and exposes these topics through the DepthAI Visualizer:

- An H.264 preview for every color and mono camera, named by socket and sensor (for example, `CAM_B (OV9282)`). Each camera uses the per-sensor resolution selected by depthai-core's `cam_test`: the largest advertised mode within 1280×800, or the smallest advertised mode when none fits. RVC2 previews are cropped down slightly when necessary to satisfy H.264 encoder size requirements. YOLO uses the RGB preview's field of view.
- A raw colorized ToF depth or thermal image for each connected ToF or thermal sensor.
- YOLO runs only on the primary RGB camera through `DetectionNetwork`, with one detections topic. It reports boxes, labels, and confidence without per-object 3D coordinates. Mono, ToF, and thermal views do not show YOLO boxes.
- Raw colorized `Depth` when the device reports a calibrated stereo pair, including color stereo pairs. Camera count alone does not enable depth. Depth shares the RGB detections overlay when it is aligned to RGB or already uses the RGB stereo camera as its native left frame. The unified Depth node uses its default automatic algorithm selection. ToF previews reuse any ToF node created by Depth.
- `IMU` accelerometer and gyroscope data when an IMU is detected. This is a structured data topic, available through `oakctl inspect dump IMU --count 5`.

Camera previews, detections, and depth run together without selecting sockets manually. The startup log lists the detected sensors, the RGB camera used for YOLO, and the stereo pair. Detections appear on the RGB preview and aligned Depth view. ToF and thermal views are independent of YOLO.

For example, OAK4-D R9 displays RGB at 1280×720 and its two mono cameras at 1280×800. OAK-D-S2 selects the 1352×1012 RGB mode and displays a 1344×1008 crop because its RVC2 H.264 encoder requires width and height multiples of 32 and 8. Its mono cameras display 1280×800.

When RGB is not the stereo pair's left camera and its preview width is a multiple of 16, Depth is aligned to the RGB preview. If RGB is the left camera, native rectified Depth already uses that view and shares its overlay without a same-socket alignment call. If the preview width prevents alignment, Depth stays native and does not show RGB boxes. The RGB and mono camera previews keep their sensor-selected resolutions.

Color and mono camera previews use the device's H.264 encoder. Depth, ToF, and thermal images reach the Visualizer as unencoded frames. Detections and IMU remain structured data. Browser playback of encoded camera topics requires a secure context: `http://localhost:8082` works in peripheral mode on the host, while remote access to the standalone app should use the oakapp base image's HTTPS endpoint (usually `https://<DEVICE_IP>:9000`). Trust its certificate in the browser before opening the Visualizer.

## Demo

![Demo](./media/demo.gif)

## Usage

Running this example requires a **Luxonis device** connected to your computer. Refer to the [documentation](https://docs.luxonis.com/software-v3/) to setup your device if you haven't done it already.

You can run the example fully on device ([`STANDALONE` mode](#standalone-mode-rvc4-only)) or using your computer as host ([`PERIPHERAL` mode](#peripheral-mode)).

Here is a list of all available parameters:

```
-d DEVICE, --device DEVICE
                      Optional name, DeviceID or IP of the camera to connect to. (default: None)
--fps FPS             Target frame rate for cameras, H.264 encoders, and stereo depth. (default: 30.0)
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

Running in peripheral mode requires a host computer and there will be communication between device and host which could affect the overall speed of the app. Below are some examples of how to run the example.

### Examples

```bash
python3 main.py
```

This will run the example with default arguments.

Use `python3 main.py --fps 15` to request 15 FPS for the camera previews, H.264 streams, and stereo depth. YOLO follows the RGB camera rate. The IMU keeps its separate 100 Hz sampling rate. The achieved frame rate depends on the device and pipeline workload.

## Standalone Mode (RVC4 only)

Running the example in the standalone mode, app runs entirely on the device.

The standalone package uses the `luxonis/oakapp-base:1.5.2` image.

To run the example in this mode, first install the `oakctl` tool using the installation instructions [here](https://docs.luxonis.com/software-v3/oak-apps/oakctl).

The app can then be run with:

```bash
oakctl connect <DEVICE_IP>
oakctl app run .
```

This will run the example with default argument values. If you want to change these values you need to edit the `oakapp.toml` file (refer [here](https://docs.luxonis.com/software-v3/oak-apps/configuration/) for more information about this configuration file).
