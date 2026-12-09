# AGENTS.md

## Summary

This is the repository reference for person detection on thermal imagery. Use it when you need the thermal-camera-specific object-detection path rather than the normal RGB camera pipeline.

## Use This Example When

- You need thermal person detection.
- You want the repo’s special-sensor detection reference.
- You need to handle thermal-camera YUV output before inference.

## Do Not Use This Example When

- You need a normal RGB object detector.
- You need standalone packaging on RVC4.
- You need stereo spatial coordinates.

## Quick Facts

- `Compatibility:` [compatibility.toml](compatibility.toml). Check device and mode requirements before running; update the declaration when changing them.
- `Category:` `neural-networks/object-detection/thermal-detection`
- `Shape:` `script`
- `Primary task:` person detection on thermal-camera imagery
- `Entrypoint:` [main.py](main.py)
- `Standalone path:` none
- `Frontend:` none
- `Runtime prerequisites:` Compatible thermal model assets; replay media can bypass the live thermal sensor.
- `Input:` live `dai.node.Thermal` output or replay video
- `Output:` `Video` and `Visualizations`
- `Models:` [depthai_models/thermal_person_detection.RVC2.yaml](depthai_models/thermal_person_detection.RVC2.yaml) when present, or a compatible CLI model slug
- `Visualizer / UI:` DepthAI Visualizer via `dai.RemoteConnection`

## Read First

- [README.md](README.md)
- [main.py](main.py)
- [utils/yuv2bgr.py](utils/yuv2bgr.py)
- [utils/arguments.py](utils/arguments.py)

## Architecture

- Live mode uses `dai.node.Thermal`.
- [utils/yuv2bgr.py](utils/yuv2bgr.py) converts the thermal camera’s YUV output into BGR for the detector.
- Replay mode uses `ReplayVideo` plus `ImageManip` to resize and convert into the detector input shape.
- `ParsingNeuralNetwork` runs the thermal person detector and publishes passthrough plus parsed detections.

## Constraints

- Replay must preserve the image format expected by the thermal detection model.

## Related Examples

- [neural-networks/object-detection/spatial-detections](https://github.com/luxonis/oak-examples/tree/main/neural-networks/object-detection/spatial-detections): use this when you need the normal RGB spatial-detection baseline
- [neural-networks/object-detection/yolo-host-decoding](https://github.com/luxonis/oak-examples/tree/main/neural-networks/object-detection/yolo-host-decoding): use this when you need host decoding on standard RGB detections
- [neural-networks/generic-example](https://github.com/luxonis/oak-examples/tree/main/neural-networks/generic-example): use this when you need the generic single-model scaffold on non-thermal input

## Validation

- `Run:` `python3 main.py`
- `Success looks like:` the Visualizer shows `Video` and `Visualizations`, and people in thermal imagery are detected
- `Common failure meaning:` the device is not a thermal OAK, the thermal conversion path is broken, or the chosen model does not match the input modality
