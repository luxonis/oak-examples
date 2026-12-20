# PoE TCP Streaming

The OAK device streams JPEG frames to a computer over TCP. The computer can send focus commands back to the camera.

## Demo

![poe_tcp_streaming](media/example.gif)

## Usage

Running this example requires a **Luxonis device** connected to your computer. Refer to the [documentation](https://docs.luxonis.com/software-v3/) to setup your device if you haven't done it already.

You can run the example fully on device ([`STANDALONE` mode](#standalone-mode-rvc4-only)) or using your computer as host ([`PERIPHERAL` mode](#peripheral-mode)).

Run `oak.py` to start the camera pipeline and `host.py` to display the video. Either script can act as the server. Start the server first, then connect the client to its IP address.

Live video uses the resolution reported by `CAM_A`, up to 1920 × 1440. File replay uses 1920 × 1440 and ignores focus commands.

In the video window, press `.` to increase manual focus, `,` to decrease it or `a` to enable autofocus. Press `q` to close the viewer. In peripheral mode, press Ctrl+C in the terminal running `oak.py` to stop the pipeline.

Run `python3 oak.py --help` to see the available options.

```text
usage: oak.py [-h] [-d DEVICE] [-media MEDIA_PATH] [-fps FPS_LIMIT]
              {server,client} ...

positional arguments:
  {server,client}       Mode of the script.
    server              Run in server mode.
    client              Run in client mode.

options:
  -h, --help            show this help message and exit
  -d DEVICE, --device DEVICE
                        Camera name, device ID or IP address. (default: None)
  -media MEDIA_PATH, --media_path MEDIA_PATH
                        Video file to stream instead of live camera input.
                        (default: None)
  -fps FPS_LIMIT, --fps_limit FPS_LIMIT
                        FPS limit. (default: 30)
```

Run `python3 host.py --help` to see the viewer options.

```text
usage: host.py [-h] {server,client} ...

positional arguments:
  {server,client}  Mode of the script.
    server         Run in server mode.
    client         Run in client mode.

options:
  -h, --help       show this help message and exit
```

## Peripheral Mode

### Installation

You need to first prepare a **Python 3.12** environment (recommended) with the following packages installed:

- [DepthAI](https://pypi.org/project/depthai/)

You can simply install them by running:

```bash
pip install -r requirements.txt
```

Running in peripheral mode requires a host computer and there will be communication between device and host which could affect the overall speed of the app. Below are some examples of how to run the example.

### Examples

#### OAK PoE as server

```bash
python3 oak.py server
```

```bash
python3 host.py client <OAK_DEVICE_IP>
```

This will run a server on the device and a client on the host computer.

#### Host computer as server

```bash
python3 host.py server
```

```bash
python3 oak.py client <HOST_IP>
```

This will run a server on the host computer and a client on the device.

## Standalone Mode (RVC4 only)

Running the example in the standalone mode, app runs entirely on the device.
To run the example in this mode, first install the `oakctl` tool using the installation instructions [here](https://docs.luxonis.com/software-v3/oak-apps/oakctl).

The app can then be run with:

```bash
oakctl connect <DEVICE_IP>
oakctl app run .
```

This will run the example with default argument values. If you want to change these values you need to edit the `oakapp.toml` file (refer [here](https://docs.luxonis.com/software-v3/oak-apps/configuration/) for more information about this configuration file).

By default, in standalone mode, the oak will run in `server` mode. To see the video stream on the host computer, you need to run the `host.py` script in `client` mode:

```bash
python3 host.py client <OAK_DEVICE_IP>
```
