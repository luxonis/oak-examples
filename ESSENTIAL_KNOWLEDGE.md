# ESSENTIAL_KNOWLEDGE.md

Shared terminology and file conventions for `oak-examples`.

## Official docs

Use these when the example's guide and code are insufficient:

- [Luxonis docs index](https://docs.luxonis.com/llms.txt)
- [DepthAI](https://docs.luxonis.com/software-v3/depthai.md), [Device](https://docs.luxonis.com/software-v3/depthai/depthai-components/device.md), [Pipeline](https://docs.luxonis.com/software-v3/depthai/depthai-components/pipeline.md), and [Nodes](https://docs.luxonis.com/software-v3/depthai/depthai-components/nodes.md)
- [Host Nodes](https://docs.luxonis.com/software-v3/depthai/depthai-components/host_nodes.md)
- [OAK Apps](https://docs.luxonis.com/software-v3/oak-apps.md), [oakctl](https://docs.luxonis.com/software-v3/oak-apps/oakctl.md), and [oakapp.toml configuration](https://docs.luxonis.com/software-v3/oak-apps/configuration.md)
- [AI inference](https://docs.luxonis.com/software-v3/ai-inference.md), [Model Zoo](https://docs.luxonis.com/software-v3/ai-inference/model-source/zoo.md), [NNArchive](https://docs.luxonis.com/software-v3/ai-inference/nn-archive.md), and [model conversion](https://docs.luxonis.com/software-v3/ai-inference/conversion.md)
- [RVC2](https://docs.luxonis.com/hardware/platform/rvc/rvc2.md) and [RVC4](https://docs.luxonis.com/hardware/platform/rvc/rvc4.md)

## Devices and platforms

- `OAK` means a DepthAI-compatible Luxonis device.
- RVC2 supports peripheral execution. RVC4 also supports standalone OAK Apps.
- Platform alone does not establish compatibility. Examples can require specific sensors, sockets, calibration, or multiple devices.

## Execution modes

- In `host` or `peripheral` mode, Python/C++ code runs on a computer connected to the OAK.
- In `standalone` mode, the packaged app runs on the RVC4 device.
- `host + standalone` means both modes are supported; `standalone-only` means only packaged execution is supported.
- `multi-device host` means one host coordinates multiple OAK devices.
- Use `oakctl` to develop, inspect, run, package, and deploy OAK apps unless the task needs a lower-level command.

## Common runtime files

- `AGENTS.md` describes the example's architecture, constraints, and validation.
- `compatibility.toml` declares supported device setups and execution modes. See [the format reference](docs/compatibility.md).
- Entrypoints are usually `main.py`, `backend/src/main.py` for frontend apps, or `src/main.cpp` for C++.
- `oakapp.toml` defines standalone packaging; its presence does not exclude peripheral use. `backend-run.sh` often supplies the effective backend command.
- `utils/arguments.py` defines CLI options.
- `depthai_models/*.yaml` contains model descriptors. Reuse these instead of copying hardcoded model settings.

## Common DepthAI concepts

- `dai.Device(...)` connects to an OAK. `with dai.Pipeline(device) as pipeline:` builds a pipeline for that device.
- `dai.RemoteConnection(...)` exposes streams, topics, and services to the DepthAI Visualizer.
- The Visualizer displays registered frame, depth, detection, and annotation topics.
- `HostNode` runs in the Python runtime, on the host computer in peripheral mode or the app CPU in standalone mode.

## Models and inference

- `HubAI` and `Model Zoo` provide models identified by slugs such as `luxonis/yolov6-nano:r2-coco-512x288`.
- `NNArchive` packages model artifacts and metadata. `ParsingNeuralNetwork` emits parsed outputs when the descriptor supports parsing.
- Check model availability for the selected platform. Generic single-model examples may not support multi-input, multi-head, multi-stage, or host-decoded models.

## Frontend and backend apps

- Frontend examples pair a Python backend with a web UI, usually wired in `frontend/src/App.tsx` or `frontend/src/main.tsx`.
- Keep topic names, service names, and frontend consumers aligned.
- Check how the example serves its frontend: peripheral static-file serving and standalone container hosting may differ.
