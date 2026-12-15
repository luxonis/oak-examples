# AGENTS.md

## Summary

This is the repository reference for hand pose plus gesture recognition. Use it when you need palm detection, hand landmarks, and gesture logic in one flow.

## Use This Example When

- You need hand landmarks and gesture labels.
- You want a two-stage palm-to-hand-landmarks pipeline.
- You need camera or replay input with packaged standalone support.

## Do Not Use This Example When

- You need face or human full-body landmarks.
- You only need palm detection.
- You need a minimal generic landmark demo.

## Quick Facts

- `Compatibility:` [compatibility.toml](compatibility.toml). Check device and mode requirements before running; update the declaration when changing them.
- `Category:` `neural-networks/pose-estimation/hand-pose`
- `Shape:` `script+standalone`
- `Primary task:` palm detection plus hand landmark estimation and gesture recognition
- `Entrypoint:` [main.py](main.py)
- `Standalone path:` [oakapp.toml](oakapp.toml)
- `Frontend:` none
- `Runtime prerequisites:` MediaPipe palm-detection and hand-landmarker models
- `Input:` camera frames by default or `ReplayVideo` via `--media_path`
- `Output:` `Video`, `Detections`, and `Pose`
- `Models:` palm-detection and hand-landmarker YAMLs in [depthai_models/](depthai_models/)
- `Visualizer / UI:` DepthAI Visualizer via `dai.RemoteConnection`

## Read First

- [README.md](README.md)
- [main.py](main.py)
- [utils/gesture_recognition.py](utils/gesture_recognition.py)
- [utils/annotation_node.py](utils/annotation_node.py)

## Architecture

- Palm detection runs first on the full frame.
- `FrameCropper.fromImgDetections` builds on-device `Sync`, `Script`, and `ImageManip` subnodes to match each palm to its frame and extract a padded, rotation-aligned crop.
- A second `ParsingNeuralNetwork` predicts landmarks from each upright hand crop.
- Host-side `GatherData` collects the landmark results for each palm. [utils/annotation_node.py](utils/annotation_node.py) maps crop keypoints into palm-detection coordinates using transformation metadata, then emits overlays with the source frame timestamp. Gesture recognition uses the upright crop coordinates.

## Constraints

- The README explicitly calls out that real-time use wants OAK4-class hardware.
- The example includes gesture recognition logic on top of landmarks; it is more than a raw hand-pose demo.
- The source stream is fixed to `768x768` in the current code path.

## Related Examples

- [neural-networks/pose-estimation/human-pose](https://github.com/luxonis/oak-examples/tree/main/neural-networks/pose-estimation/human-pose): use this when you need person pose instead of hands
- [neural-networks/pose-estimation/animal-pose](https://github.com/luxonis/oak-examples/tree/main/neural-networks/pose-estimation/animal-pose): use this when you need another detect-then-pose pattern
- [neural-networks/face-detection/fatigue-detection](https://github.com/luxonis/oak-examples/tree/main/neural-networks/face-detection/fatigue-detection): use this when you need another landmark-heavy two-stage flow

## Validation

- `Run:` `python3 main.py`
- `Success looks like:` the Visualizer shows hand detections and pose overlays, and gesture logic reacts to visible hands
- `Common failure meaning:` palm detection is unstable, crops are misaligned, or the run is too heavy for the target device/FPS
