# AGENTS.md

## Summary

This is the repository reference for combining segmentation with unified depth and cropping the depth image by mask. Use it when you need segmentation-aware depth visualization rather than a plain segmentation effect.

## Use This Example When

- You need segmentation fused with depth.
- You want one example that outputs segmentation, cutout, and depth views together.
- You need a packaged stereo-plus-segmentation baseline.

## Do Not Use This Example When

- You only need background blur.
- You only need a point cloud or generic depth.
- You need instance segmentation with 3D measurements instead of semantic masking.

## Quick Facts

- `Compatibility:` [compatibility.toml](compatibility.toml). Check device and mode requirements before running; update the declaration when changing them.
- `Category:` `neural-networks/segmentation/depth-crop`
- `Shape:` `script+standalone`
- `Primary task:` crop depth by semantic segmentation mask
- `Entrypoint:` [main.py](main.py)
- `Standalone path:` [oakapp.toml](oakapp.toml)
- `Frontend:` none
- `Runtime prerequisites:` DeepLabV3+ segmentation model.
- `Input:` live color plus stereo pair
- `Output:` `Segmentation`, `Cutout`, and `Depth`
- `Models:` DeepLabV3+ YAMLs in [depthai_models/](depthai_models/)
- `Visualizer / UI:` DepthAI Visualizer via `dai.RemoteConnection`

## Read First

- [README.md](README.md)
- [main.py](main.py)
- [utils/annotation_node.py](utils/annotation_node.py)
- [utils/arguments.py](utils/arguments.py)

## Architecture

- `CAM_A` provides the RGB source.
- `Depth` owns depth-source selection and aligns depth back to the color stream.
- The color stream is resized into the segmentation model input shape.
- [utils/annotation_node.py](utils/annotation_node.py) consumes the preview, depth, and segmentation mask and emits three derived output frames, each encoded before visualization.

## Constraints

- The startup guard requires at least three connected cameras. CAM_A needs calibrated alignment to the selected stereo depth source; the schema cannot express an arbitrary sensor count.
- Depth and masks must use the undistorted preview's pixel grid.
- Output streams are encoded views, not raw tensors.
- This is semantic segmentation plus depth masking, not object-instance-aware 3D measurement.

## Related Examples

- [neural-networks/segmentation/blur-background](https://github.com/luxonis/oak-examples/tree/main/neural-networks/segmentation/blur-background): use this when you only need segmentation-based blur
- [depth-measurement/measurement-3d/rgbd-pointcloud](https://github.com/luxonis/oak-examples/tree/main/depth-measurement/measurement-3d/rgbd-pointcloud): use this when you need RGBD/point-cloud output instead of segmentation masking
- [depth-measurement/measurement-3d/box-measurement](https://github.com/luxonis/oak-examples/tree/main/depth-measurement/measurement-3d/box-measurement): use this when you need 3D measurement built on a semantic/instance understanding of the scene

## Validation

- `Run:` `python3 main.py`
- `Success looks like:` the Visualizer shows `Segmentation`, `Cutout`, and `Depth`, with the depth view restricted by the segmentation mask
- `Common failure meaning:` stereo alignment is wrong, the device lacks the required camera topology, or the segmentation mask no longer matches the color/depth projection assumptions
