# OAK Examples

> ⚠️ **Looking for the old DepthAIv2 examples?**\
> Check out the [`master` branch](https://github.com/luxonis/oak-examples/tree/master) for legacy content and examples built with the previous DepthAIv2 version.

[![Forum](https://img.shields.io/badge/Forum-discuss-orange)](https://discuss.luxonis.com/)
[![Docs](https://img.shields.io/badge/Docs-DepthAI-yellow)](https://docs.luxonis.com)

The repository contains various demonstrations, tutorials, and examples showcasing different capabilities of DepthAI and OAK devices. Each category focuses on specific aspects of the technology.

Click on any category below to explore detailed examples for that specific domain.

## Getting the examples

To clone the repository, use the following:

```
git clone --depth 1 --branch main https://github.com/luxonis/oak-examples.git
```

Afterwards, navigate to desired application as listed below

## Python environment

**Python 3.12 is recommended** for running examples on your computer. Create a virtual environment with `python3.12 -m venv .venv`, activate it, and install the selected example's `requirements.txt`.

The Linux peripheral test matrix includes **Python 3.10, 3.12, and 3.14**, with **3.12 as the default**. Some examples have dependency-specific restrictions; see the [testing guide](tests/README.md). Standalone OAK apps use the Python runtime in their `oakapp.toml` base image.

The [compatibility schema and checker](docs/compatibility.md) describe device requirements and let you inspect whether connected OAK devices meet them. Example-specific declarations will be added separately.

## Categories

### [📱 Apps](apps/)

<table>
  <tr>
    <td width="50%" valign="top">
      <img src="apps/default-app/media/demo.gif" alt="Apps Demo">
    </td>
    <td width="50%" valign="middle" align="center">
      Ready-to-use applications built with DepthAI, demonstrating real-world use cases and implementations. Here are also demos that we present at different conferences showing advanced use cases.
      <br><br>
      <a href="apps/">📱 Explore Apps</a>
    </td>
  </tr>
</table>

### [🏎️ C++ Examples](cpp/)

<table>
  <tr>
    <td width="50%" valign="top">
      <img src="cpp/camera_stream/media/camera_stream.gif" alt="C++ Camera Stream Demo">
    </td>
    <td width="50%" valign="middle" align="center">
      Explore DepthAIv3 examples implemented in C++, including host builds and OAK app deployment guides. Start with the camera_stream sample to learn how to stream frames from a native depthai-core application.
      <br><br>
      <a href="cpp/">🏎️ Explore C++ Examples</a>
    </td>
  </tr>
</table>

### [🎥 Camera Controls](camera-controls/)

<table>
  <tr>
    <td width="50%" valign="top">
      <img src="camera-controls/manual-camera-control/media/example.gif" alt="Camera Controls Demo">
    </td>
    <td width="50%" valign="middle" align="center">
      Examples demonstrating various camera control features like focus, exposure, white balance, and other camera parameters.
      <br><br>
      <a href="camera-controls/">🎥 Explore Camera Controls</a>
    </td>
  </tr>
</table>

### [🔌 Integrations](integrations/)

<table>
  <tr>
    <td width="50%" valign="top">
      <img src="integrations/hub-snaps-events/media/snap.png" alt="Integrations Demo">
    </td>
    <td width="50%" valign="middle" align="center">
      Shows how to integrate DepthAI with <a href="https://hub.luxonis.com/">Luxonis Hub</a>, <a href="https://docs.foxglove.dev/docs/introduction/">Foxglove</a>, <a href="https://rerun.io/docs/getting-started/what-is-rerun">Rerun</a> and <a href="https://roboflow.com">Roboflow</a>.
      <br><br>
      <a href="integrations/">🔌 Explore Integrations</a>
    </td>
  </tr>
</table>

### [🖥️ Custom Frontend](custom-frontend/)

<table>
  <tr>
    <td width="50%" valign="top">
      <img src="custom-frontend/open-vocabulary-object-detection/media/dynamic_yolo_world.gif" alt="Custom Frontend Demo">
    </td>
    <td width="50%" valign="middle" align="center">
      Examples showing how to implement a custom Front-End application using React and <a href="https://www.npmjs.com/package/@luxonis/depthai-viewer-common?activeTab=readme">@luxonis/depthai-viewer-common</a> package to connect to DepthAI application.
      <br><br>
      <a href="custom-frontend/">🖥️ Explore Custom Frontend</a>
    </td>
  </tr>
</table>

### [📏 Depth Measurement](depth-measurement/)

<table>
  <tr>
    <td width="50%" valign="top">
      <img src="depth-measurement/stereo-runtime-configuration/media/example.png" alt="Depth Measurement Demo">
    </td>
    <td width="50%" valign="middle" align="center">
      Demonstrations of depth perception capabilities, including spatial calculations, depth visualization, and 3D measurements including pointcloud.
      <br><br>
      <a href="depth-measurement/">📏 Explore Depth Measurement</a>
    </td>
  </tr>
</table>

### [🧠 Neural Networks](neural-networks/)

<table>
  <tr>
    <td width="50%" valign="top">
      <img src="neural-networks/object-detection/spatial-detections/media/spatial-detections.gif" alt="Neural Networks Demo">
    </td>
    <td width="50%" valign="middle" align="center">
      Comprehensive collection of AI model usage, including object detection, classification, segmentation, and many more.
      <br><br>
      <a href="neural-networks/">🧠 Explore Neural Networks</a>
    </td>
  </tr>
</table>

### [🔄 Streaming](streaming/)

<table>
  <tr>
    <td width="50%" valign="top">
      <img src="streaming/poe-mqtt/media/mqtt_client.gif" alt="Streaming Demo">
    </td>
    <td width="50%" valign="middle" align="center">
      Examples showing different ways to stream data from DepthAI devices. This includes MJPEG, H.264, H.265, MQTT, TCP, RTSP, and WebRTC.
      <br><br>
      <a href="streaming/">🔄 Explore Streaming</a>
    </td>
  </tr>
</table>

### [📚 Tutorials](tutorials/)

<table>
  <tr>
    <td width="50%" valign="top">
      <img src="tutorials/qr-with-tiling/media/example.gif" alt="Tutorials Demo">
    </td>
    <td width="50%" valign="middle" align="center">
      Explore a variety of step-by-step guides and educational content designed to help you master DepthAI. Whether you're a beginner looking to get started or an experienced user aiming to explore advanced topics, these tutorials cover a range of concepts, from basic camera usage and displaying detections to working with custom models and multiple devices.
      <br><br>
      <a href="tutorials/">📚 Explore Tutorials</a>
    </td>
  </tr>
</table>

## License

Unless otherwise noted in a subdirectory or file header, this repository is
licensed under the Apache License 2.0. See [LICENSE](LICENSE).
