# Calibration

An offline calibration app for stereo, ToF and FFC devices. It checks the calibration between the device's cameras with [Dynamic Calibration](https://docs.luxonis.com/hardware/platform/depth/dynamic-calibration/), recalibrates them, saves the result to the device, and restores earlier calibrations. It needs no network connection; links to the calibration guides appear once the docs site is reachable.

![Checking and recalibrating an OAK4-D in the Calibration app](media/demo.gif)

The demo is sped up while the app collects images.

## Features

- **Check calibration**: compares the current calibration with what the scene supports and rates it Good, Can be improved or Needs recalibration.
- **Recalibrate**: solves new extrinsics, shows the rotation change and Sampson error, and lets you try the result on the streams before saving it.
- **Save to device**: writes the cameras' calibration to EEPROM, keeps board information, verifies the written data and restores the previous calibration if the readback differs.
- **Restore**: every saved or restored calibration keeps a copy of the one it replaced, so you can return to it or to the factory calibration.
- **Multi-camera and FFC rigs**: cameras whose views overlap are calibrated together, one group at a time. An FFC board whose cameras are not yet calibrated to each other asks for the camera poses first, and shows them in a 3D sensor view as you enter or drag them. Rough angles are enough, but measure the distances between the lens centers: Dynamic Calibration cannot, and depth is only as accurate as they are.
- **ToF devices**: the color and stereo cameras are recalibrated; the ToF sensor keeps its factory calibration, which needs a calibration board to change.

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
--storage STORAGE     Directory for the history of replaced calibrations. (default: data/ next to this README)
```

### Calibrating

1. Point the camera at a static, well-lit scene with plenty of texture.
2. Click **Check calibration** and move the camera slowly until the green area covers the whole image.
3. If the verdict is not Good, click **Recalibrate** and repeat the movement.
4. Click **Try without saving** to see the new calibration on the depth preview, then **Save to device**.

If a run stops for lack of coverage, the images collected so far are kept. Force the run to solve with them, or run it again to start over with a better covered scene.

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

Once the app is built and running you can access the DepthAI Viewer locally by opening `https://<OAK4_IP>:9000/` in your browser (the exact URL will be shown in the terminal output).

The calibration history is kept in the app's storage directory on the device.
