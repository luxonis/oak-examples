# AGENTS.md

## Summary

This is the repository reference for host-run Foundation Stereo inference compared against device stereo output. Use it when you need a heavyweight host compute baseline rather than an on-device packaged app.

## Use This Example When

- You need Foundation Stereo specifically.
- You want a host-processing comparison against `StereoDepth`.
- You need control over input resolution profiles and on-demand inference.

## Do Not Use This Example When

- You need standalone packaging.
- You need a lightweight stereo example.
- You need continuous on-device NN inference.

## Quick Facts

- `Compatibility:` [compatibility.toml](compatibility.toml). Check device and mode requirements before running; update the declaration when changing them.
- `Category:` `neural-networks/depth-estimation/foundation-stereo`
- `Shape:` `script`
- `Primary task:` compare host-run Foundation Stereo with device disparity
- `Entrypoint:` [main.py](main.py)
- `Standalone path:` none
- `Frontend:` none
- `Runtime prerequisites:` Host model dependencies and sufficient host compute.
- `Input:` live stereo images
- `Output:` `FS Result`, `Disparity`, `Rectified right`, and `Rectified left`
- `Models:` Foundation Stereo is downloaded/managed through [utils/fs_inferer.py](utils/fs_inferer.py) rather than packaged YAML files in this example directory
- `Visualizer / UI:` DepthAI Visualizer via `dai.RemoteConnection`

## Read First

- [README.md](README.md)
- [main.py](main.py)
- [utils/fs_inferer.py](utils/fs_inferer.py)
- [utils/utility.py](utils/utility.py)
- [utils/arguments.py](utils/arguments.py)

## Architecture

- `StereoDepth` produces the device disparity and rectified left/right streams.
- [utils/fs_inferer.py](utils/fs_inferer.py) is a host node that consumes rectified stereo frames and emits Foundation Stereo results.
- Resolution handling comes from [utils/utility.py](utils/utility.py) and the `--resolution` profile.
- The main loop triggers host inference with the `f` key rather than re-running the model every frame automatically.

## Constraints

- The startup guard requires at least three connected cameras; the schema cannot express an arbitrary sensor count.

## Related Examples

- [neural-networks/depth-estimation/crestereo-depth-matching](https://github.com/luxonis/oak-examples/tree/main/neural-networks/depth-estimation/crestereo-depth-matching): use this when you want an on-device neural stereo baseline
- [neural-networks/depth-estimation/neural-depth](https://github.com/luxonis/oak-examples/tree/main/neural-networks/depth-estimation/neural-depth): use this when you want Luxonis NeuralDepth on RVC4
- [depth-measurement/stereo-on-host](https://github.com/luxonis/oak-examples/tree/main/depth-measurement/stereo-on-host): use this when the main goal is host stereo benchmarking without Foundation Stereo

## Validation

- `Run:` `python3 main.py`
- `Interaction:` press `f` to trigger Foundation Stereo inference
- `Success looks like:` the Visualizer shows rectified frames, device disparity, and `FS Result`
- `Common failure meaning:` host compute is insufficient, the device lacks the required camera topology, or the operator expected continuous inference instead of the current on-demand flow
