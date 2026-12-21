# AGENTS.md

## Summary

This is the repository reference for tiling-based QR detection with host-side decode. Use it when you need the repo’s clearest SAHI-style small-object detection tutorial.

## Use This Example When

- You need QR detection on small codes that benefit from tiling.
- You want a tiled detector followed by host-side decode.
- You need camera or replay input with adjustable grid size.

## Do Not Use This Example When

- You need a simple single-pass detector.
- You need pure OCR rather than QR detection plus decode.

## Quick Facts

- `Category:` `tutorials/qr-with-tiling`
- `Shape:` `script+standalone`
- `Primary task:` detect small QR codes by tiling the image and decode them on the host side
- `Entrypoint:` [main.py](main.py)
- `Standalone path:` [oakapp.toml](oakapp.toml)
- `Frontend:` none
- `Runs on:` RVC2 peripheral, RVC4 peripheral, and RVC4 standalone
- `Requires:` QRDet model assets, `pyzbar`/`zbar` for decoding labels, and host or packaged runtime support for `HostNode` processing
- `Input:` live camera by default or `ReplayVideo` via `--media_path`
- `Output:` `Video`, `Visualizations`, and `Tiling grid`
- `Models:` QRDet YAMLs in [depthai_models/](depthai_models/)
- `Visualizer / UI:` DepthAI Visualizer via `dai.RemoteConnection`

## Read First

- [README.md](README.md)
- [main.py](main.py)
- [utils/host_qr_scanner.py](utils/host_qr_scanner.py)
- [utils/merge_img_detections.py](utils/merge_img_detections.py)
- [utils/arguments.py](utils/arguments.py)
- [oakapp.toml](oakapp.toml)

## Architecture

- [main.py](main.py) splits each frame into overlapping tiles with `Tiling`, crops them with `FrameCropper`, and runs QRDet on each tile.
- `GatherData` and [utils/merge_img_detections.py](utils/merge_img_detections.py) merge tile detections back into image space.
- Native `ImgDetectionsFilter` runs NMS with `suppressWithinInputs` on the merged message. Keep the reference frame transformation so the filter can compare boxes in pixels.
- [utils/host_qr_scanner.py](utils/host_qr_scanner.py) optionally decodes each detected QR crop with `pyzbar` and emits both annotation output and grid visualization.

## Constraints

- The decoder retries clipped QR codes with a wider crop. The code center must lie inside the original detection box to exclude neighboring codes.
- Both platforms support the tiling/cropping pipeline with the pinned dependencies; RVC2 runs host-side processing on the connected computer.
- If `pyzbar` is unavailable, detections still exist but decoded labels remain empty in [utils/host_qr_scanner.py](utils/host_qr_scanner.py).
- Without tile positions, `draw_grid()` returns `None`. Skip the grid overlay and keep publishing detections.
- Each tile needs a separate inference. Larger grids reduce throughput.

## Related Examples

- [tutorials/full-fov-nn](https://github.com/luxonis/oak-examples/tree/main/tutorials/full-fov-nn): use this when you need resize/FOV tradeoffs instead of tiled inference
- [neural-networks/ocr/general-ocr](https://github.com/luxonis/oak-examples/tree/main/neural-networks/ocr/general-ocr): use this when you need general text OCR rather than QR detection
- [neural-networks/object-detection/yolo-host-decoding](https://github.com/luxonis/oak-examples/tree/main/neural-networks/object-detection/yolo-host-decoding): use this when you need host-side detection processing without the tiling/decode pattern

## Validation

- `Run:` `python3 main.py`
- `Larger grid:` `python3 main.py -r 3 -c 3`
- `Success looks like:` the Visualizer shows `Video`, `Visualizations`, and `Tiling grid`, and decoded QR labels appear when `pyzbar` is available
- `Common failure meaning:` `zbar`/`pyzbar` is missing, or the user expects high FPS despite tiled multi-pass inference
