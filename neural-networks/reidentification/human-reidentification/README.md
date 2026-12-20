# Human Re-Identification

The example assigns labels to people it recognizes across video frames. Choose a detection and recognition model pair with `--identify`.

- `pose` uses [SCRFD Person Detection](https://models.luxonis.com/luxonis/scrfd-person-detection/c3830468-3178-4de6-bc09-0543bbe28b1c) and [OSNet](https://models.luxonis.com/luxonis/osnet/6d853621-818b-4fa4-bd9a-d9bdcb5616e6).
- `face` uses [SCRFD Face Detection](https://models.luxonis.com/luxonis/scrfd-face-detection/1f3d7546-66e4-43a8-8724-2fa27df1096f) and [ArcFace](https://models.luxonis.com/luxonis/arcface/e24a577e-e2ff-4e4f-96b7-4afb63155eac).

The matcher compares each detection with saved embeddings and skips scores below `--cos_similarity_threshold`. It assigns labels in order of decreasing similarity. Each label can appear only once per frame. Unmatched detections get new labels. People who look alike can still swap labels between frames.

## Demo

[![human pose reidentification](media/human_pose_reidentification.gif)](media/human_pose_reidentification.gif)

<sup>[Source](https://www.pexels.com/video/happy-people-walking-on-green-grass-7551577/)</sup>

## Usage

Running this example requires a **Luxonis device** connected to your computer. Refer to the [documentation](https://docs.luxonis.com/software-v3/) to setup your device if you haven't done it already.

You can run the example fully on device ([`STANDALONE` mode](#standalone-mode-rvc4-only)) or using your computer as host ([`PERIPHERAL` mode](#peripheral-mode)).

Run `python3 main.py --help` to see the available options.

```text
usage: main.py [-h] [-d DEVICE] [-fps FPS_LIMIT] [-media MEDIA_PATH]
               [-id {pose,face}] [-cos COS_SIMILARITY_THRESHOLD]

options:
  -h, --help            show this help message and exit
  -d DEVICE, --device DEVICE
                        Camera name, device ID or IP address.
  -fps FPS_LIMIT, --fps_limit FPS_LIMIT
                        Frame rate limit in fps. Defaults to 2 on RVC2 and 10
                        on RVC4.
  -media MEDIA_PATH, --media_path MEDIA_PATH
                        Video file to replay instead of live camera input.
  -id {pose,face}, --identify {pose,face}
                        Match people by body or face (default: pose).
  -cos COS_SIMILARITY_THRESHOLD, --cos_similarity_threshold COS_SIMILARITY_THRESHOLD
                        Minimum cosine similarity. Defaults to 0.8 for pose
                        and 0.1 for face.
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

This will run the example with the default device and camera input.

```bash
python3 main.py --media <PATH_TO_VIDEO>
```

This will run the example with the default device and the video file.

## Standalone Mode (RVC4 only)

Running the example in the standalone mode, app runs entirely on the device.
To run the example in this mode, first install the `oakctl` tool using the installation instructions [here](https://docs.luxonis.com/software-v3/oak-apps/oakctl).

The app can then be run with:

```bash
oakctl connect <DEVICE_IP>
oakctl app run .
```

This will run the example with default argument values. If you want to change these values you need to edit the `oakapp.toml` file (refer [here](https://docs.luxonis.com/software-v3/oak-apps/configuration/) for more information about this configuration file).
