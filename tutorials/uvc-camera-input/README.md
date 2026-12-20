# UVC Camera Input

This example captures frames from a USB UVC camera with OpenCV, wraps them as DepthAI `ImgFrame` messages, and feeds them into a DepthAI pipeline. The included pipeline sends the frames through an `ImageManip` node before publishing them to the DepthAI Visualizer.

Use this when you want to prototype a non-onboard camera as an image source for DepthAI nodes such as `ImageManip`, `NeuralNetwork`, or `DetectionNetwork`.

## Usage

Connect a Luxonis device. For live input, attach a USB UVC camera to the computer or device that runs the Python process.

- In peripheral mode, the UVC camera must be attached to the host computer.
- In standalone mode on RVC4, the UVC camera must be attached to the OAK device and visible as `/dev/video*`.

The default source is `auto`, which searches Linux USB video nodes and uses the first one that produces frames. On Windows it falls back to OpenCV camera index `0`.

To replay a video, use `--uvc-device path/to/clip.mp4`. Playback follows the frame rate reported by OpenCV when available and stops at the end of the file.

Run `python3 main.py --help` to see the available options.

```text
usage: main.py [-h] [-d DEVICE] [--uvc-device UVC_DEVICE] [--width WIDTH]
               [--height HEIGHT] [--fps FPS] [--fourcc FOURCC]
               [--buffer-size BUFFER_SIZE] [--output-width OUTPUT_WIDTH]
               [--output-height OUTPUT_HEIGHT] [--max-frames MAX_FRAMES]
               [--fps-log-interval FPS_LOG_INTERVAL] [--http-port HTTP_PORT]

options:
  -h, --help            show this help message and exit
  -d DEVICE, --device DEVICE
                        DepthAI device name, device ID or IP address.
                        (default: None)
  --uvc-device UVC_DEVICE
                        Use 'auto', a device path such as /dev/video2, an
                        OpenCV index or a video file. (default: auto)
  --width WIDTH         Requested UVC capture width. (default: 1920)
  --height HEIGHT       Requested UVC capture height. (default: 1080)
  --fps FPS             Requested UVC capture FPS. (default: 5)
  --fourcc FOURCC       Camera FOURCC such as MJPG or YUYV (default: '').
  --buffer-size BUFFER_SIZE
                        Requested OpenCV capture buffer size. Use 0 to keep
                        the backend default. (default: 4)
  --output-width OUTPUT_WIDTH
                        ImageManip output width. Defaults to the requested
                        capture width. (default: None)
  --output-height OUTPUT_HEIGHT
                        ImageManip output height. Defaults to the requested
                        capture height. (default: None)
  --max-frames MAX_FRAMES
                        Stop after this many frames. Use 0 to run until
                        interrupted. (default: 0)
  --fps-log-interval FPS_LOG_INTERVAL
                        Print measured delivered FPS every N seconds. Use 0 to
                        disable periodic logging. (default: 5.0)
  --http-port HTTP_PORT
                        HTTP port used by the DepthAI Visualizer connection.
                        (default: 8082)
```

## Peripheral Mode

### Installation

Prepare a **Python 3.12** environment (recommended) with the required packages:

```bash
pip install -r requirements.txt
```

### Examples

Run with automatic UVC detection:

```bash
python3 main.py
```

Run against a known Linux video node:

```bash
python3 main.py --uvc-device /dev/video2 --width 1920 --height 1080 --fps 5
```

Request MJPEG from a camera that supports higher Full HD frame rates:

```bash
python3 main.py --uvc-device /dev/video2 --width 1920 --height 1080 --fps 30 --fourcc MJPG
```

## Standalone Mode (RVC4 only)

Running in standalone mode runs the host node on the OAK device CPU. The `oakapp.toml` includes optional access to `/dev/video0` through `/dev/video9` so a UVC camera plugged into the OAK device can be opened from the container.

```bash
oakctl connect <DEVICE_IP>
oakctl app run .
```

Override the UVC device or format without editing the script:

```bash
oakctl app run . --env UVC_DEVICE=/dev/video2 --env UVC_WIDTH=1920 --env UVC_HEIGHT=1080 --env UVC_FPS=30 --env UVC_FOURCC=MJPG
```

## Notes

This example does not replace the physical onboard `Camera` sockets (`CAM_A`, `CAM_B`, etc.). It creates a host-produced `ImgFrame` stream that can be linked to compatible DepthAI nodes.
