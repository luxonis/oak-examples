# QR Code Detection with Tiling

[QRDet](https://models.luxonis.com/luxonis/qrdet/d1183a0f-e9a0-4fa2-8437-f2f5b0181739) looks for QR codes in each tile of the image. This helps it find small codes, but each extra tile adds another inference per frame. The host decodes the detected codes. See [SAHI](https://github.com/obss/sahi) for more on tiled detection.

This example supports RVC2 and RVC4 in peripheral mode, and RVC4 in standalone mode. QR decoding requires the zbar shared library as well as `pyzbar`.

If a tile cuts through a code, the decoder tries a wider crop of the original frame. It accepts a code only if its center falls inside the detection box. If the detector misses a large code across several tiles, try the full frame with `-r 1 -c 1`.

## Demo

![example](media/example.gif)

## Usage

Running this example requires a **Luxonis device** connected to your computer. Refer to the [documentation](https://docs.luxonis.com/software-v3/) to setup your device if you haven't done it already.

You can run the example fully on device ([`STANDALONE` mode](#standalone-mode-rvc4-only)) or using your computer as host ([`PERIPHERAL` mode](#peripheral-mode)).

Run `python3 main.py --help` to see the available options.

```text
usage: main.py [-h] [-d DEVICE] [-fps FPS_LIMIT] [-media MEDIA_PATH] [-r ROWS]
               [-c COLUMNS] [-is {2160p,1080p,720p}]

options:
  -h, --help            show this help message and exit
  -d DEVICE, --device DEVICE
                        Camera name, device ID or IP address. (default: None)
  -fps FPS_LIMIT, --fps_limit FPS_LIMIT
                        FPS limit for the model runtime. (default: 15)
  -media MEDIA_PATH, --media_path MEDIA_PATH
                        Video file to replay instead of live camera input.
                        (default: None)
  -r ROWS, --rows ROWS  Number of rows in the grid. (default: 2)
  -c COLUMNS, --columns COLUMNS
                        Number of columns in the grid. (default: 2)
  -is {2160p,1080p,720p}, --input_size {2160p,1080p,720p}
                        Input video resolution. (default: 1080p)
```

## Peripheral Mode

### Installation

You need to first prepare a **Python 3.12** environment (recommended) with the following packages installed:

- [DepthAI](https://pypi.org/project/depthai/),
- [DepthAI Nodes](https://pypi.org/project/depthai-nodes/).

Install the zbar library:

```
sudo apt-get install libzbar0
```

You can simply install them by running:

```bash
pip install -r requirements.txt
```

Running in peripheral mode requires a host computer and there will be communication between device and host which could affect the overall speed of the app. Below are some examples of how to run the example.

### Examples

```bash
python3 main.py
```

This will run the QR Code Detection with Tiling example with the default device and camera input.

```bash
python3 main.py -fps 10
```

This will run the QR Code Detection with Tiling example with the default device at 10 FPS.

```bash
python3 main.py -media /path/to/media.mp4
```

Use `-fps` to lower the replay rate if the detector skips frames.

```bash
python3 main.py -r 3 -c 3
```

This splits the image into three rows and three columns.

## Standalone Mode (RVC4 only)

Running the example in the standalone mode, app runs entirely on the device.
To run the example in this mode, first install the `oakctl` tool using the installation instructions [here](https://docs.luxonis.com/software-v3/oak-apps/oakctl).

The app can then be run with:

```bash
oakctl connect <DEVICE_IP>
oakctl app run .
```

This will run the example with default argument values. If you want to change these values you need to edit the `oakapp.toml` file (refer [here](https://docs.luxonis.com/software-v3/oak-apps/configuration/) for more information about this configuration file).
