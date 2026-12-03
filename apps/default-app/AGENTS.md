# AGENTS.md

## Summary

This baseline packaged application checks every connected camera sensor and IMU, runs YOLO once on RGB, and publishes H.264 camera previews. Detections appear on RGB and aligned Depth views. It uses the default Visualizer without a custom frontend.

## Use This Example When

- You need a packaged DepthAI app rather than a one-off script.
- You want to check all connected cameras alongside detections, optional depth, and IMU data.
- You need a baseline that works in peripheral mode and also has an RVC4 standalone packaging path.
- You want the simplest starting point under `apps/` before moving to a more specialized app.

## Do Not Use This Example When

- You need a custom browser UI or frontend/backend service interaction.
- You need spatial detections fused into one composed view.
- You need ROS, C++, or multi-device behavior.
- You need a task-specific multi-stage pipeline rather than a baseline app shell.

## Quick Facts

- `Category:` `apps/default-app`
- `Shape:` `script+standalone`
- `Primary task:` check all sensors + YOLO detections + optional unified depth
- `Entrypoint:` [main.py](main.py)
- `Standalone path:` [oakapp.toml](oakapp.toml)
- `Frontend:` none
- `Runs on:` RVC2 peripheral, RVC4 peripheral, and RVC4 standalone packaging
- `Requires:` a Luxonis device; stereo depth requires a calibrated stereo pair
- `Input:` all discovered color, mono, ToF, and thermal cameras; optional IMU
- `Output:` encoded per-socket camera previews, RGB detections, optional raw `Depth` with the RGB detection overlay when aligned, and optional `IMU` data
- `Models:` platform-specific YOLOv6 Nano descriptors in [depthai_models/](depthai_models/)
- `Visualizer / UI:` DepthAI Visualizer via `dai.RemoteConnection`

## Read First

- [main.py](main.py): full pipeline, platform branching, encoder setup, and optional stereo logic
- [utils/arguments.py](utils/arguments.py): CLI surface
- [depthai_models/yolov6_nano_r2_coco.RVC2.yaml](depthai_models/yolov6_nano_r2_coco.RVC2.yaml): default RVC2 model descriptor
- [depthai_models/yolov6_nano_r2_coco.RVC4.yaml](depthai_models/yolov6_nano_r2_coco.RVC4.yaml): default RVC4 model descriptor
- [oakapp.toml](oakapp.toml): standalone packaging and model bundle wiring

## Architecture

- The script creates one `dai.Device` and one `dai.RemoteConnection`.
- It discovers cameras using `getConnectedCameraFeatures()` and creates the appropriate `Camera`, `ToF`, or `Thermal` node per socket, following the sensor-type discovery used by depthai-core's `utilities/cam_test.py`.
- Use the first supported sensor type as the native type: some mono sensors also advertise COLOR support.
- It resolves a platform-specific YOLOv6 Nano YAML and builds one `DetectionNetwork` fed only by the primary color camera. The network runs one inference per RGB frame and does not compute per-object spatial coordinates.
- Each color/mono sensor uses `cam_test`'s per-sensor resolution selection: the largest advertised mode within 1280x800, or the smallest mode when none fits. RVC2 H.264 previews round down to a width multiple of 32 and a height multiple of 8. The detector input is resized from the RGB preview, so its boxes overlay that image directly. The RGB preview is undistorted when used for depth alignment.
- `--fps` sets the target camera, H.264 encoder, and stereo depth rates (default 30). YOLO follows the RGB camera rate; IMU sampling remains 100 Hz.
- No detections are published for other camera views. Aligned Depth shares the RGB Visualizer group so it shows the same boxes without a second inference.
- Each color and mono camera preview has its own H.264 encoder; no duplicate primary-camera video topic is published.
- If `getStereoPairs()` reports a calibrated pair, `Depth` reuses the existing camera nodes. When RGB is not the pair's left camera and its preview width is a multiple of 16, align Depth to that preview and show its RGB detection overlay. When RGB is the left camera, native rectified Depth shares the overlay without a same-socket alignment call. Other widths keep native Depth without the overlay; the RVC2 aligner rejects those widths.
- Resize only the RGB NV12 preview with `ImageManip` for YOLO. Reuse the RGB preview for depth alignment. RVC4 allows at most three outputs per camera, including any stereo input; do not request separate NN/alignment camera outputs.
- Leave the Depth algorithm at its default `AUTO`. It infers resolution from the existing cameras. Publish ToF streams after wiring Depth, reusing any ToF nodes it created so each sensor is opened once.
- An optional `IMU` node publishes raw accelerometer and gyroscope reports.

## Data Flow

- `each color/mono camera -> NV12 preview -> VideoEncoder (H.264) -> socket/sensor topic`
- `RGB NV12 preview -> ImageManip -> DetectionNetwork -> RGB detections topic`
- `stereo depth -> align to RGB preview when needed and supported -> ApplyDepthColormap -> Depth topic`; RGB-aligned Depth shares the detections overlay
- `ToF -> ApplyDepthColormap -> socket/sensor ToF depth topic`; `Thermal -> color -> socket/sensor Thermal topic`
- `IMU -> IMU` structured data topic

## Modification Guide

- `Safe to change:` encoder profile, topic names, IR projector usage, RGB output sizes, model YAML defaults
- `Requires care:` platform-specific RVC2 versus RVC4 NN configuration, RGB-depth alignment, sensor-type discovery, encoded stream size assumptions
- `Likely to break if changed blindly:` removing the platform branch, assuming every device has stereo cameras, changing model filenames without updating `main.py`

## Common Adaptations

- `To swap the default detector:` change the platform YAML files in [depthai_models/](depthai_models/) or point `main.py` at another descriptor
- `To remove depth:` keep only the RGB and detection branches in [main.py](main.py)
- `To change encoded output:` edit the `VideoEncoder` settings in [main.py](main.py)
- `To build a richer app:` start here for packaging shape, then compare against [apps/conference-demos/rgb-depth-connections](https://github.com/luxonis/oak-examples/tree/main/apps/conference-demos/rgb-depth-connections) or [custom-frontend/raw-stream](https://github.com/luxonis/oak-examples/tree/main/custom-frontend/raw-stream)

## Constraints

- Stereo output is conditional on device-reported calibration, not the number or type of camera sensors. Color stereo pairs are valid too.
- YOLO is omitted when no color camera is present. RGB detections also overlay Depth when it is aligned to the RGB preview.
- Use distinct Visualizer `group` values per camera. Give aligned Depth the RGB group and native Depth its own group.
- ToF and thermal streams are independent of YOLO and stereo depth.
- The colorized depth image is made on the host and published without encoding. Camera previews use device H.264 encoders. Encoded browser playback works at localhost or an HTTPS endpoint.
- IMU is a structured data topic; use `oakctl inspect dump IMU --count 5` to inspect its measurements.
- The optional stereo branch enables the IR dot projector only when an IR driver is detected; it reports a failed enable attempt without stopping the app.
- Keep one camera node per socket so `Depth` can reuse it on both platforms.

## Non-Obvious Repo Conventions

- [oakapp.toml](oakapp.toml) adds an RVC4 standalone path but does not make the example standalone-only.
- `assign_frontend_port = true` is present in [oakapp.toml](oakapp.toml), but this example still uses the default Visualizer rather than a custom frontend.
- The model YAML is loaded by filename in the example directory, not by an explicit `depthai_models/...` path string.
- Depth is added only after runtime stereo-pair discovery, not by a fixed device compatibility table in code.

## Related Examples

- [neural-networks/generic-example](https://github.com/luxonis/oak-examples/tree/main/neural-networks/generic-example): use this when you want a more generic single-model scaffold
- [apps/conference-demos/rgb-depth-connections](https://github.com/luxonis/oak-examples/tree/main/apps/conference-demos/rgb-depth-connections): use this when you need a composed RGB-depth visualization with spatial detections
- [neural-networks/object-detection/spatial-detections](https://github.com/luxonis/oak-examples/tree/main/neural-networks/object-detection/spatial-detections): use this when spatial coordinates matter more than baseline app packaging
- [tutorials/camera-demo](https://github.com/luxonis/oak-examples/tree/main/tutorials/camera-demo): use this when you want a smaller camera-streaming baseline

## Validation

- `Run:` `python3 main.py`
- `Standalone run:` `oakctl app run .`
- `Success looks like:` every discovered camera has a visible image, detections appear on RGB and aligned Depth but not on other cameras, optional depth is visible, and an available IMU produces messages
- `Live proof:` use `oakctl inspect topics` to confirm camera previews are `EncodedFrame` and colorized depth is `ImgFrame`; inspect the RGB detections and `IMU` with `oakctl inspect dump`. Check the browser on localhost or HTTPS to confirm that images render and boxes appear on RGB and aligned Depth only.
- `Common failure meaning:` device connection failed or the expected model YAML is missing. A missing `Depth` topic is expected when there is no calibrated stereo pair.
