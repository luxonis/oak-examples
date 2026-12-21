#!/usr/bin/env python3
"""Offline CLI tool to reprocess any saved camera calibration dataset without a connected device.

Example:
    python3 process_dataset.py camera_calibration_output/dataset_20261222_001500
    python3 process_dataset.py camera_calibration_output/dataset_20261222_001500 --square-cm 3.2
    python3 process_dataset.py camera_calibration_output/dataset_20261222_001500 --extrinsics-only --intrinsics-file calib.json
"""

import argparse
import json
from pathlib import Path
from typing import Dict

import depthai as dai
import numpy as np

from utils.camera_calibration import CameraCalib, calibrate_rig, rectified_preview_png
from utils.charuco import MARKER_RATIO, BoardSpec, load_dataset
from utils.eeprom import apply_rig
from utils.validation import report as build_report


def _load_fixed_intrinsics(path: Path, board: dict) -> Dict[str, CameraCalib]:
    handler = dai.CalibrationHandler(str(path))
    out: Dict[str, CameraCalib] = {}
    for s in board.get("cameras", {}):
        sock = getattr(dai.CameraBoardSocket, s)
        try:
            K, w, h = handler.getDefaultIntrinsics(sock)
            dist = np.asarray(handler.getDistortionCoefficients(sock), dtype=np.float64)
            fisheye = handler.getDistortionModel(sock) == dai.CameraModel.Fisheye
        except RuntimeError:
            continue
        out[s] = CameraCalib(
            np.asarray(K, dtype=np.float64),
            dist[:4] if fisheye else dist,
            "fisheye" if fisheye else "perspective",
            (int(w), int(h)),
            source="reused",
        )
    return out


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Reprocess a saved camera-calibration dataset offline."
    )
    parser.add_argument("dataset", type=Path, help="Dataset directory containing session_meta.json and camera folders.")
    parser.add_argument("--board-config", type=Path, default=None, help="Override board_config JSON.")
    parser.add_argument("--squares-x", type=int, default=None)
    parser.add_argument("--squares-y", type=int, default=None)
    parser.add_argument("--square-cm", type=float, default=None)
    parser.add_argument("--marker-cm", type=float, default=None)
    parser.add_argument("--dictionary", type=str, default=None)
    parser.add_argument("--extrinsics-only", action="store_true", help="Reuse intrinsics from --intrinsics-file.")
    parser.add_argument("--intrinsics-file", type=Path, default=None, help="DepthAI calibration JSON for fixed intrinsics.")
    parser.add_argument("--output-json", type=Path, default=None, help="Write DepthAI EEPROM JSON to this path.")
    args = parser.parse_args()

    meta_path = args.dataset / "session_meta.json"
    meta = json.loads(meta_path.read_text()) if meta_path.exists() else {}

    if args.board_config is not None:
        raw = json.loads(args.board_config.read_text())
        board = raw.get("board_config", raw)
        for cam in board.get("cameras", {}).values():
            cam.setdefault("enabled", True)
            cam.setdefault("model", "perspective")
    elif "board" in meta:
        board = meta["board"]
    else:
        raise SystemExit("No session_meta.json found; pass --board-config.")

    ch = dict(meta.get("target", {}).get("charuco", {}))
    if args.squares_x is not None:
        ch["squaresX"] = args.squares_x
    if args.squares_y is not None:
        ch["squaresY"] = args.squares_y
    if args.square_cm is not None:
        ch["squareCm"] = args.square_cm
        if args.marker_cm is None:
            ch["markerCm"] = round(args.square_cm * MARKER_RATIO, 4)
    if args.marker_cm is not None:
        ch["markerCm"] = args.marker_cm
    if args.dictionary is not None:
        ch["dictionary"] = args.dictionary

    spec = BoardSpec.from_dict(ch)
    names = {s: c["name"] for s, c in board["cameras"].items() if c.get("enabled", True)}
    print(f"Loading dataset {args.dataset} ({spec.squares_x}x{spec.squares_y}, square={spec.square_cm} cm)...")
    obs = load_dataset(args.dataset, names, spec, progress=lambda f, st: print(f"  [{f*100:5.1f}%] {st}"))

    fixed = _load_fixed_intrinsics(args.intrinsics_file, board) if args.intrinsics_file else None
    extrinsics_only = bool(args.extrinsics_only)
    rig = calibrate_rig(
        board,
        obs,
        spec,
        fixed_intrinsics=fixed if extrinsics_only else None,
        extrinsics_only=extrinsics_only,
        progress=lambda f, st: print(f"  [{f*100:5.1f}%] {st}"),
    )
    res = build_report(rig, None, board, obs, spec)
    report_path = args.dataset / "reprocessed_report.json"
    report_path.write_text(json.dumps(res, indent=2) + "\n")

    rect = rectified_preview_png(rig, board, args.dataset, obs)
    if rect is not None:
        (args.dataset / "rectified_preview.png").write_bytes(rect)

    out_json = args.output_json or (args.dataset / "reprocessed_calibration.json")
    handler = dai.CalibrationHandler(str(args.intrinsics_file)) if args.intrinsics_file else dai.CalibrationHandler()
    updated = apply_rig(handler, rig, board)
    updated.eepromToJsonFile(str(out_json))

    print("\n=== Summary ===")
    for cam in res["cameras"]:
        print(f"  {cam['name']:8s} ({cam['socket']}, {cam['source']}): RMS={cam['rmsNew']:.3f} px ({cam['views']} views)")
    for pair in res["pairs"]:
        b_str = f", baseline={pair['baselineCm']:.2f} cm" if pair.get("baselineCm") is not None else ""
        print(f"  {pair['from']} -> {pair['to']}: cross-reproj={pair['newPx']:.3f} px ({pair['views']} views){b_str}")
    if res["stereo"]:
        print(f"  Stereo epipolar error: {res['stereo']['epipolarNew']:.3f} px")
    if res["problems"]:
        print("PROBLEMS:", res["problems"])
    if res["warnings"]:
        print("WARNINGS:", res["warnings"])
    print(f"Saved report -> {report_path}")
    print(f"Saved EEPROM JSON -> {out_json}")


if __name__ == "__main__":
    main()
