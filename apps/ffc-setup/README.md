# FFC Setup

A setup app for OAK FFC devices that runs fully offline. It detects which camera ports hold a camera module and streams every connected sensor, so you can check that each module works, which port it sits in and how it is mounted. It is meant as the default app on OAK 4 FFC; on other OAK devices it lists and streams their cameras the same way.

![Covering a camera to find its port in the FFC Setup app](media/demo.gif)

## Features

- **Port overview**: lists every port of the board, with the sensor, camera module, resolution and focus type of each connected camera. Empty ports are listed too on boards the app knows (OAK 4 FFC).
- **Live preview of every camera**: each color and mono camera streams an H.264 preview with its port and sensor name drawn in the corner.
- **Works offline**: the frontend is bundled with the app and needs no network connection.
- **Recovers from failures**: the app starts before the device is connected and waits for it. If the cameras cannot start or the device loses power, the app shows the error and retries, on its own every few seconds or when you click **Try again**. After a power cycle it detects the camera modules again, and you can swap in a different OAK device without restarting the app.

## Usage

Running this example requires a **Luxonis device** connected to your computer. Refer to the [documentation](https://docs.luxonis.com/software-v3/) to set up your device if you haven't done it already.

You can run the example fully on device ([`STANDALONE` mode](#standalone-mode-rvc4-only)) or using your computer as host ([`PERIPHERAL` mode](#peripheral-mode)).

Here is a list of all available parameters:

```
-d DEVICE, --device DEVICE
                      Optional name, DeviceID or IP of the camera to connect to. (default: None)
--no-frontend         Use a separate frontend server. (default: False)
--frontend-dir FRONTEND_DIR
                      Directory containing the built frontend index.html. (default: None)
```

### Checking the cameras

1. Turn the device off, connect the camera modules and turn it on again. Camera modules must not be connected or disconnected while the device is powered.
2. Start the app and check that every module you connected is listed under **Camera ports**.
3. Cover a lens with your hand: the video of that camera goes dark, and its label names the port it is connected to.
4. Hold up a page of text to check that each camera is mounted upright and not mirrored.

## Peripheral Mode

### Installation

You need to first prepare a **Python 3.10+** environment with the following packages installed:

- [DepthAI](https://pypi.org/project/depthai/),
- [DepthAI Nodes](https://pypi.org/project/depthai-nodes/).

You can simply install them by running:

```bash
pip install -r backend/requirements.txt
```

Running in peripheral mode also requires a built frontend:

```bash
cd frontend
npm ci
npm run build
cd ..
```

### Running

```bash
python3 backend/src/main.py
```

Then open `http://localhost:8082` in your browser.

## Standalone Mode (RVC4 only)

Running the example in the standalone mode, app runs entirely on the device.
To run the example in this mode, first install the `oakctl` tool using the installation instructions [here](https://docs.luxonis.com/software-v3/oak-apps/oakctl).

The app can then be run with:

```bash
oakctl connect <DEVICE_IP>
oakctl app run .
```

Once the app is built and running you can access the app by opening `https://<OAK4_IP>:9000/` in your browser (the exact URL will be shown in the terminal output).
