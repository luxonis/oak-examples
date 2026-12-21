#!/usr/bin/env python3
"""Guided Camera Calibration App (port of depthai calibrate.py for RVC2 & RVC4)."""

import functools
import os
import threading
from datetime import timedelta
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Dict, List

import depthai as dai

from utils.arguments import initialize_argparser
from utils.board_config import SUPPORTED_SENSOR_TYPES, load_boards
from utils.capture_node import CaptureNode, DatasetReplay
from utils.session import Session

FRONTEND_PORT = 8082
DEFAULT_FRONTEND_DIST = Path(__file__).parent / "frontend" / "dist"
LIVE_WIDTH = 640


def _serve_frontend(frontend_dir: Path) -> None:
    if (frontend_dir / "index.html").exists():
        handler = functools.partial(
            SimpleHTTPRequestHandler, directory=str(frontend_dir)
        )
        try:
            server = ThreadingHTTPServer(("0.0.0.0", FRONTEND_PORT), handler)
        except OSError as e:
            raise SystemExit(
                f"Port {FRONTEND_PORT} is in use ({e.strerror}); stop the other app instance first."
            )
        threading.Thread(target=server.serve_forever, daemon=True).start()
        print(f"Open http://localhost:{FRONTEND_PORT} in your browser")
    else:
        print(
            f"Frontend not built at {frontend_dir}; run `npm install && npm run build` in frontend/."
        )


def _new_gate(pipeline: dai.Pipeline, out: dai.Node.Output):
    gate = pipeline.create(dai.node.Gate)
    gate.initialConfig.open = False
    out.link(gate.input)
    return gate, gate.inputControl.createInputQueue()


def _replay_names(boards, features, dataset_dir: Path) -> Dict[str, str]:
    found: Dict[str, str] = {}
    connected = {f.socket.name for f in features}
    for name in boards.names:
        for socket, cam in boards.get(name)["cameras"].items():
            if socket in connected and (dataset_dir / cam["name"]).is_dir():
                found.setdefault(socket, cam["name"])
    if not found:
        # Fallback: match socket names or rgb/left/right directly.
        defaults = {"CAM_A": "rgb", "CAM_B": "left", "CAM_C": "right"}
        for s in sorted(connected):
            for cand in (defaults.get(s, ""), s, s.lower()):
                if cand and (dataset_dir / cand).is_dir():
                    found[s] = cand
                    break
    return found


def main() -> None:
    _, args = initialize_argparser()

    # Standalone (RVC4): the OAK agent serves the static frontend. Peripheral: serve local build.
    if not args.no_frontend and "OAKAPP_STATIC_FRONTEND_PATH" not in os.environ:
        frontend_dir = args.frontend_dir or DEFAULT_FRONTEND_DIST
        _serve_frontend(frontend_dir)

    visualizer = dai.RemoteConnection(serveFrontend=False)
    device = dai.Device(dai.DeviceInfo(args.device)) if args.device else dai.Device()
    fps = float(args.capture_fps)
    nv12 = dai.ImgFrame.Type.NV12

    boards = load_boards(args.boards_dir, args.output_dir)
    all_features = device.getConnectedCameraFeatures()
    features = [
        f
        for f in all_features
        if f.supportedTypes and f.supportedTypes[0] in SUPPORTED_SENSOR_TYPES
    ]
    if not features:
        raise SystemExit("No color or mono cameras detected on this device.")

    with dai.Pipeline(device) as pipeline:
        control_queues: Dict[str, dai.InputQueue] = {}
        af_sockets: List[str] = []

        if args.replay_dataset:
            names = _replay_names(boards, features, args.replay_dataset)
            if not names:
                raise SystemExit(
                    f"{args.replay_dataset} has no camera folders matching connected cameras."
                )
            replay = pipeline.create(DatasetReplay).build(
                args.replay_dataset, names, fps=fps, set_seconds=5.0
            )
            capture = pipeline.create(CaptureNode).build(
                replay.live_out, replay.full_out, list(names), replay.request_full
            )
        else:
            live_sync = pipeline.create(dai.node.Sync)
            live_sync.setSyncThreshold(timedelta(milliseconds=80))
            full_sync = pipeline.create(dai.node.Sync)
            full_sync.setSyncThreshold(timedelta(seconds=0.5 / max(fps, 1.0)))
            full_gates: Dict[str, dai.InputQueue] = {}
            sockets: List[str] = []

            for f in features:
                s = f.socket.name
                sockets.append(s)
                cam = pipeline.create(dai.node.Camera).build(f.socket, sensorFps=fps)
                width = min(f.width, LIVE_WIDTH)
                height = max(2, round(f.height * width / f.width / 2) * 2)
                live = cam.requestOutput((width, height), type=nv12, fps=fps)
                full = cam.requestFullResolutionOutput(type=nv12, fps=fps)

                live.link(live_sync.inputs[s])
                gate, full_gates[s] = _new_gate(pipeline, full)
                gate.output.link(full_sync.inputs[s])

                if f.hasAutofocus:
                    af_sockets.append(s)
                    control_queues[s] = cam.inputControl.createInputQueue()

            # Open full-resolution gates for 3 frames so Sync pairs reliably,
            # while group_gate forwards only 1 synchronized group across the link.
            group_gate, group_control = _new_gate(pipeline, full_sync.out)

            def request_full(_sockets: List[str]) -> None:
                group_control.send(dai.GateControl.openGate(1))
                for queue in full_gates.values():
                    queue.send(dai.GateControl.openGate(3, fps))

            capture = pipeline.create(CaptureNode).build(
                live_sync.out,
                group_gate.output,
                sockets,
                request_full,
                control_queues=control_queues,
                af_sockets=af_sockets,
            )

        for socket, out in capture.previews.items():
            visualizer.addTopic(socket, out)

        session = Session(device, boards, capture, features, args)
        capture._on_af_locked = session.on_af_locked

        visualizer.registerService("Camera Calib State", session.state)
        visualizer.registerService("Camera Calib Action", session.action)
        visualizer.registerService("Board Preview", session.board_preview)
        visualizer.registerService("Rectified Preview", session.rectified_preview)

        pipeline.start()
        print("Camera Calibration pipeline started.")
        visualizer.registerPipeline(pipeline)

        while pipeline.isRunning():
            if visualizer.waitKey(1) == ord("q"):
                break


if __name__ == "__main__":
    main()
