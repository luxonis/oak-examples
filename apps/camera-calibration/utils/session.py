"""Calibration flow state machine: setup, capture, processing, results, dataset history, and flashing.

The frontend polls `state()` and sends `action()`. Lock order is always Session -> CaptureNode.
"""

import base64
import copy
import json
import math
import threading
import time
from dataclasses import replace
from datetime import datetime
from pathlib import Path
from typing import Dict, List, Optional, Sequence, Tuple

import cv2
import depthai as dai

from .board_config import (
    Boards,
    board_from_device,
    prepare,
    problems as board_problems,
)
from .camera_calibration import (
    CalibrationError,
    CameraCalib,
    Rig,
    calibrate_rig,
    rectified_preview_png,
    rig_to_3d,
)
from .charuco import (
    DICTIONARIES,
    MARKER_RATIO,
    PRESET_BOARDS,
    BoardSpec,
    load_dataset,
    preset_list,
    render_png,
)
from .capture_node import CaptureNode
from .depth_verification import DepthVerification, NativeStereo
from .device_info import read_device_info
from .eeprom import (
    apply_rig,
    read_stored_intrinsics,
    rig_from_handler,
    verify_flashed_calibration,
)
from .validation import report as build_report

SETUP, CAPTURE, PROCESSING, RESULTS = "setup", "capture", "processing", "results"
FROM_DEVICE = "From connected device"
RESULT_KEYS = ("cameras", "pairs", "stereo", "problems", "warnings")

ACTIONS: Dict[str, Tuple[str, ...]] = {
    "select_board": (SETUP,),
    "set_board": (SETUP,),
    "set_mode": (SETUP,),
    "set_target": (SETUP,),
    "measure_af": (SETUP,),
    "lock_af": (SETUP,),
    "start_capture": (SETUP,),
    "process_saved": (SETUP,),
    "set_auto": (CAPTURE,),
    "capture": (CAPTURE,),
    "undo_set": (CAPTURE,),
    "set_view": (CAPTURE,),
    "back": (CAPTURE,),
    "process": (CAPTURE,),
    "cancel": (PROCESSING,),
    "recapture": (RESULTS,),
    "flash": (RESULTS,),
    "reset": (RESULTS,),
}


def _default_target() -> dict:
    sx, sy, sq, _, _ = PRESET_BOARDS["charuco_24inch_13x7"]
    return {
        "mode": "screen",
        "presetId": "charuco_24inch_13x7",
        "boardFixed": True,
        "charuco": {
            "squaresX": sx,
            "squaresY": sy,
            "squareCm": sq,
            "markerCm": round(sq * MARKER_RATIO, 4),
            "dictionary": "DICT_4X4_1000",
            "legacyPattern": True,
        },
    }


class Session:
    def __init__(
        self,
        device: dai.Device,
        boards: Boards,
        capture: CaptureNode,
        features: Sequence[dai.CameraFeatures],
        args,
        stereo: Optional[NativeStereo] = None,
    ) -> None:
        self._lock = threading.Lock()
        self._id = int(time.time() * 1000)
        self._device = device
        self._boards = boards
        self._capture = capture
        self._native_stereo = stereo
        self._features = list(features)
        self._args = args
        self._out: Path = Path(args.output_dir)
        self._out.mkdir(parents=True, exist_ok=True)

        self._files: Dict[str, dict] = {}
        if args.board_config is not None:
            raw = json.loads(Path(args.board_config).read_text())
            bc = raw.get("board_config", raw)
            label = Path(args.board_config).stem
            self._files[label] = bc

        self._names: List[str] = [FROM_DEVICE] + sorted(self._files) + [
            n.removesuffix(".json") for n in boards.names
        ]

        self._stored_calibs: Dict[str, CameraCalib] = {}
        self._stored_summary: Dict[str, dict] = {}
        self._device_info: dict = {}
        self._refresh_device_calibration()

        self._mode: str = "full"  # 'full' | 'extrinsics_only'
        self._target: dict = self._read_last_target()

        self._board: dict = {"name": "", "cameras": {}}
        self._source: str = "none"
        self._board_info: Tuple[str, str] = ("", "")

        calibration = device.readCalibration2()
        if args.board_config is not None:
            label = Path(args.board_config).stem
            self._select(label, f"file: {Path(args.board_config).name}")
        else:
            detected = (
                boards.detect(calibration.getEepromData(), device.getDeviceName()) or ""
            ).removesuffix(".json")
            if detected:
                self._select(detected, f"detected: {detected}.json")
            else:
                self._select(FROM_DEVICE, "connected device")

        # Lock autofocus cameras to their initial lens positions so focus doesn't drift during setup.
        self._apply_initial_focus_locks()

        self._cancel = threading.Event()
        self._message, self._message_ok = "", False
        self._reset()

    def _refresh_device_calibration(self) -> None:
        stored_calibs, stored_summary = read_stored_intrinsics(
            self._device, self._features, self._args.intrinsics_file
        )
        device_info = read_device_info(self._device, self._features)
        with self._lock:
            self._stored_calibs, self._stored_summary = stored_calibs, stored_summary
            self._device_info = device_info

    def _apply_initial_focus_locks(self) -> None:
        for s, cam in self._board.get("cameras", {}).items():
            if cam.get("connected") and cam.get("hasAutofocus"):
                self._capture.lock_focus(s, int(cam.get("lensPosition", 135)))

    def on_af_locked(self, socket: str, position: int) -> None:
        """Called by CaptureNode when AF settle completes."""
        with self._lock:
            cam = self._board.get("cameras", {}).get(socket)
            if cam is not None:
                cam["lensPosition"] = int(position)
                self._message = f"Focus settled and locked on {cam['name']} ({socket}) at {position}."
                self._message_ok = True

    def _read_last_target(self) -> dict:
        cfg_path = self._out / "target_config.json"
        if cfg_path.exists():
            try:
                data = json.loads(cfg_path.read_text())
                BoardSpec.from_dict(data["charuco"])
                if data.get("mode") in ("screen", "printed"):
                    return data
            except (OSError, KeyError, ValueError, TypeError):
                pass
        return _default_target()

    def _save_last_target(self) -> None:
        try:
            (self._out / "target_config.json").write_text(
                json.dumps(self._target, indent=2) + "\n"
            )
        except OSError:
            pass

    def _get_board_template(self, name: str) -> dict:
        if name in self._files:
            return copy.deepcopy(self._files[name])
        return self._boards.get(f"{name}.json")

    def _select(self, name: str, source: str) -> None:
        if name == FROM_DEVICE:
            raw = board_from_device(self._features, self._device.readCalibration2())
        else:
            raw = self._get_board_template(name)
        self._board = prepare(raw, self._features, self._stored_summary)
        self._board["name"] = name
        self._source = source
        self._board_info = (
            raw.get("name") or self._device_info.get("boardName") or name,
            raw.get("revision") or self._device_info.get("boardRev") or "",
        )

    def _reset(self) -> None:
        self._phase = SETUP
        self._spec: Optional[BoardSpec] = None
        self._dir: Optional[Path] = None
        self._progress: Tuple[float, str] = (0.0, "")
        self._rig: Optional[Rig] = None
        self._obs: dict = {}
        self._result: Optional[dict] = None
        self._rectified_png: Optional[bytes] = None
        self._flashed = False
        self._saving_calibration = False
        self._depth_verification: Optional[DepthVerification] = None
        self._backup: Optional[str] = None
        self._report_path: Optional[str] = None
        self._calib_path: Optional[str] = None

    def _list_datasets(self) -> List[dict]:
        out: List[dict] = []
        if not self._out.exists():
            return out
        for d in sorted(self._out.glob("dataset_*"), reverse=True)[:15]:
            if not d.is_dir():
                continue
            meta_path = d / "session_meta.json"
            sets_path = d / "sets.json"
            meta = {}
            if meta_path.exists():
                try:
                    meta = json.loads(meta_path.read_text())
                except (OSError, ValueError):
                    pass
            set_count = 0
            if sets_path.exists():
                try:
                    set_count = len(json.loads(sets_path.read_text()).get("sets", []))
                except (OSError, ValueError):
                    pass
            if set_count == 0:
                cam_dirs = [p for p in d.iterdir() if p.is_dir()]
                set_count = max((len(list(c.glob("*.png"))) for c in cam_dirs), default=0)
            if set_count == 0:
                continue
            out.append(
                {
                    "name": d.name,
                    "path": str(d),
                    "sets": set_count,
                    "boardName": meta.get("board", {}).get("name", ""),
                    "mode": meta.get("mode", "full"),
                    "createdAt": meta.get("createdAt", ""),
                }
            )
        return out

    # ---- DepthAI RemoteConnection services ----

    def board_preview(self, request: dict) -> dict:
        try:
            spec = BoardSpec.from_dict(request)
        except (KeyError, ValueError, TypeError) as e:
            return {"error": str(e)}
        png = render_png(spec, width_px=int(request.get("widthPx", 1200)))
        return {
            "png": base64.b64encode(png).decode(),
            "widthCm": spec.squares_x * spec.square_cm,
            "heightCm": spec.squares_y * spec.square_cm,
        }

    def rectified_preview(self, _request: dict) -> dict:
        with self._lock:
            png = self._rectified_png
        if png is None:
            return {"png": None}
        return {"png": base64.b64encode(png).decode()}

    def depth_preview(self, request: dict) -> dict:
        try:
            view = request.get("view", "overlay")
            if view not in ("overlay", "camera", "depth"):
                return {"error": "Choose the overlay, camera preview, or depth map."}
            roi = tuple(float(v) for v in request.get("roi", (0.35, 0.35, 0.65, 0.65)))
            x0, y0, x1, y1 = roi
            if not (0 <= x0 < x1 <= 1 and 0 <= y0 < y1 <= 1):
                return {"error": "Select an area inside the depth preview."}
            with self._lock:
                stereo = self._result.get("stereo") if self._result else None
                if self._phase != RESULTS or self._rig is None or stereo is None:
                    return {"error": "Finish calibrating a stereo pair to verify depth."}
                if self._native_stereo is None:
                    return {"error": "Depth verification needs two connected cameras."}
                left, right = stereo["left"], stereo["right"]
                if self._depth_verification is None:
                    self._depth_verification = DepthVerification(
                        self._rig, left, right, self._native_stereo
                    )
                verifier = self._depth_verification
            pair = self._capture.latest_stereo(left, right)
            if pair is None:
                return {"error": f"Waiting for live frames from {left} and {right}."}
            captured_at, frames = pair
            return verifier.preview(
                frames, roi, view, captured_at=captured_at, last_frame=request.get("lastFrame")
            )
        except (CalibrationError, cv2.error, RuntimeError, TypeError, ValueError) as e:
            return {"error": str(e)}

    def state(self, _request: dict) -> dict:
        with self._lock:
            capture = dict(self._capture.state()) if self._phase == CAPTURE else None
            cap_msg = (capture or {}).pop("message", "")
            message = cap_msg or self._message
            ref = self._device_info.get("rig", {}).get("reference")
            new_rig = rig_to_3d(self._rig, self._board, reference=ref) if self._rig else None
            return {
                "session": self._id,
                "phase": self._phase,
                "message": message,
                "messageOk": bool(message) and self._message_ok and not cap_msg,
                "device": self._device_info,
                "boardNames": self._names,
                "boardSource": self._source,
                "board": self._board,
                "boardProblems": board_problems(
                    self._board, extrinsics_only=(self._mode == "extrinsics_only")
                )
                if self._board.get("cameras")
                else ["Select a board config."],
                "mode": self._mode,
                "target": self._target,
                "presets": preset_list(),
                "dictionaries": DICTIONARIES,
                "af": self._capture.af_state(),
                "datasets": self._list_datasets() if self._phase == SETUP else [],
                "capture": capture or None,
                "processing": {
                    "progress": self._progress[0],
                    "stage": self._progress[1],
                }
                if self._phase == PROCESSING
                else None,
                "cameraResult": self._result
                and {k: self._result[k] for k in RESULT_KEYS},
                "hasRectifiedPreview": self._rectified_png is not None,
                "newRig": new_rig,
                "datasetPath": str(self._dir) if self._dir else None,
                "reportPath": self._report_path,
                "calibPath": self._calib_path,
                "problems": self._blockers(),
                "dryRun": bool(self._args.dry_run),
                "flashed": self._flashed,
                "savingCalibration": self._saving_calibration,
                "canRecapture": self._phase == RESULTS and self._capture.can_resume(self._dir),
                "backupPath": self._backup,
            }

    def action(self, request: dict) -> dict:
        name = str(request.get("action", ""))
        with self._lock:
            if self._phase not in ACTIONS.get(name, ()):
                return {
                    "ok": False,
                    "error": f"'{name}' is not available in the {self._phase} step.",
                }
            if self._saving_calibration:
                return {"ok": False, "error": "Calibration save is in progress."}
            self._message, self._message_ok = "", False
            error = getattr(self, f"_do_{name}")(request)
            if error:
                self._message = error
                self._message_ok = False
            return {"ok": False, "error": error} if error else {"ok": True}

    def _blockers(self) -> List[str]:
        if self._result is None:
            return []
        return list(self._result.get("problems", []))

    # ---- Setup actions ----

    def _do_select_board(self, req: dict) -> Optional[str]:
        name = str(req.get("name", ""))
        if name not in self._names:
            return f"Unknown board config '{name}'."
        self._select(name, "selected")
        self._apply_initial_focus_locks()
        return None

    def _do_set_board(self, req: dict) -> Optional[str]:
        board = req.get("board")
        if not isinstance(board, dict) or "cameras" not in board:
            return "Invalid board config."
        old_cams = self._board.get("cameras", {})
        self._board = board
        for s, cam in board["cameras"].items():
            if cam.get("hasAutofocus") and cam.get("connected"):
                old_lp = old_cams.get(s, {}).get("lensPosition")
                new_lp = int(cam.get("lensPosition", 135))
                if old_lp != new_lp:
                    self._capture.lock_focus(s, new_lp)
        return None

    def _do_set_mode(self, req: dict) -> Optional[str]:
        mode = str(req.get("mode", "full"))
        if mode not in ("full", "extrinsics_only"):
            return f"Unknown calibration mode '{mode}'."
        self._mode = mode
        if mode == "extrinsics_only":
            # Lock autofocus cameras to their stored EEPROM lens positions to keep stored intrinsics valid.
            for s, cam in self._board.get("cameras", {}).items():
                st = cam.get("storedIntrinsics") or {}
                lp = st.get("lensPosition")
                if cam.get("hasAutofocus") and cam.get("connected") and lp is not None:
                    cam["lensPosition"] = int(lp)
                    self._capture.lock_focus(s, int(lp))
        return None

    def _do_set_target(self, req: dict) -> Optional[str]:
        target = req.get("target")
        if not isinstance(target, dict):
            return "Invalid target config."
        mode = target.get("mode")
        if mode not in ("screen", "printed"):
            return "Target mode must be 'screen' or 'printed'."
        try:
            spec = BoardSpec.from_dict(target.get("charuco", {}))
        except (KeyError, ValueError, TypeError) as e:
            return str(e)
        preset_id = str(target.get("presetId", "custom"))
        board_fixed = True if mode == "screen" else bool(target.get("boardFixed", False))
        self._target = {
            "mode": mode,
            "presetId": preset_id,
            "boardFixed": board_fixed,
            "charuco": spec.to_dict(),
        }
        self._save_last_target()
        return None

    def _do_measure_af(self, req: dict) -> Optional[str]:
        socket = req.get("socket")
        if socket:
            sockets = [str(socket)]
        else:
            sockets = [
                s
                for s, c in self._board.get("cameras", {}).items()
                if c.get("enabled") and c.get("connected") and c.get("hasAutofocus")
            ]
        err = self._capture.start_af_measure(sockets)
        if err:
            return err
        self._message = "Measuring best autofocus position — aim camera at target..."
        self._message_ok = True
        return None

    def _do_lock_af(self, req: dict) -> Optional[str]:
        socket = str(req.get("socket", ""))
        cam = self._board.get("cameras", {}).get(socket)
        if cam is None:
            return f"Unknown camera '{socket}'."
        pos = max(0, min(255, int(req.get("lensPosition", cam.get("lensPosition", 135)))))
        cam["lensPosition"] = pos
        self._capture.lock_focus(socket, pos)
        self._message = f"Locked {cam['name']} focus at {pos}."
        self._message_ok = True
        return None

    def _do_start_capture(self, req: dict) -> Optional[str]:
        extrinsics_only = self._mode == "extrinsics_only"
        bprobs = board_problems(self._board, extrinsics_only=extrinsics_only)
        if bprobs:
            return bprobs[0]
        target = self._target
        try:
            spec = BoardSpec.from_dict(target["charuco"])
        except (KeyError, ValueError, TypeError) as e:
            return str(e)
        if target["mode"] == "screen" and "squareCm" in req:
            try:
                square_cm = float(req["squareCm"])
            except (TypeError, ValueError, OverflowError):
                return "Enter the measured square size in cm."
            if not math.isfinite(square_cm) or square_cm <= 0:
                return "Enter the measured square size in cm."
            spec = replace(
                spec,
                square_cm=square_cm,
                marker_cm=spec.marker_cm / spec.square_cm * square_cm,
            )
            if error := spec.problem():
                return error
            target = {**target, "charuco": spec.to_dict()}

        # Ensure all enabled AF cameras are locked before capture begins.
        af = self._capture.af_state()
        for s, cam in self._board.get("cameras", {}).items():
            if cam.get("enabled") and cam.get("hasAutofocus"):
                if af.get(s, {}).get("status") == "measuring":
                    return f"Wait for autofocus measurement on {cam['name']} to settle first."
                self._capture.lock_focus(s, int(cam.get("lensPosition", 135)))

        ts = datetime.now().strftime("%Y%m%d_%H%M%S")
        dataset_dir = self._out / f"dataset_{ts}"
        dataset_dir.mkdir(parents=True, exist_ok=True)
        (dataset_dir / "session_meta.json").write_text(
            json.dumps(
                {
                    "createdAt": datetime.now().isoformat(timespec="seconds"),
                    "mode": self._mode,
                    "target": target,
                    "board": self._board,
                    "device": {
                        "name": self._device_info.get("name"),
                        "id": self._device_info.get("id"),
                        "platform": self._device_info.get("platform"),
                    },
                },
                indent=2,
            )
            + "\n"
        )
        self._spec = spec
        self._dir = dataset_dir
        self._capture.start(
            self._board,
            spec,
            board_fixed=bool(target.get("boardFixed", False)),
            extrinsics_only=extrinsics_only,
            dataset_dir=dataset_dir,
            resume=False,
        )
        if target is not self._target:
            self._target = target
            self._save_last_target()
        self._phase = CAPTURE
        return None

    def _do_process_saved(self, req: dict) -> Optional[str]:
        path = Path(str(req.get("path", "")))
        if not path.is_dir():
            return f"Saved dataset not found: {path}"
        meta_path = path / "session_meta.json"
        board = copy.deepcopy(self._board)
        spec_dict = self._target["charuco"]
        if meta_path.exists():
            try:
                meta = json.loads(meta_path.read_text())
                if "board" in meta and meta["board"].get("cameras"):
                    # Keep current hardware storedIntrinsics overlay if sockets match.
                    board = meta["board"]
                if "target" in meta and "charuco" in meta["target"]:
                    spec_dict = meta["target"]["charuco"]
            except (OSError, ValueError):
                pass
        # Allow overriding ChArUco spec with current UI target if requested.
        if req.get("useCurrentTarget"):
            spec_dict = self._target["charuco"]
        try:
            spec = BoardSpec.from_dict(spec_dict)
        except (KeyError, ValueError, TypeError) as e:
            return str(e)
        self._board = board
        self._spec = spec
        self._dir = path
        self._start_processing()
        return None

    # ---- Capture actions ----

    def _do_set_auto(self, req: dict) -> Optional[str]:
        self._capture.action("set_auto", bool(req.get("value", True)))
        return None

    def _do_capture(self, _req: dict) -> Optional[str]:
        if not self._capture.action("capture"):
            return "A capture is already in progress."
        return None

    def _do_undo_set(self, _req: dict) -> Optional[str]:
        if not self._capture.action("undo_set"):
            return "Nothing to undo."
        return None

    def _do_set_view(self, req: dict) -> Optional[str]:
        self._capture.action("set_view", req.get("pair"))
        return None

    def _do_back(self, _req: dict) -> Optional[str]:
        self._capture.stop()
        self._phase = SETUP
        return None

    def _do_process(self, _req: dict) -> Optional[str]:
        if not self._capture.state().get("canProcess"):
            return "Need at least 5 captured sets per camera and pair before processing."
        self._capture.stop()
        self._start_processing()
        return None

    # ---- Processing ----

    def _start_processing(self) -> None:
        self._cancel.clear()
        self._progress = (0.0, "Loading full-resolution images...")
        self._phase = PROCESSING
        board = copy.deepcopy(self._board)
        spec = self._spec
        dataset_dir = self._dir
        extrinsics_only = self._mode == "extrinsics_only"
        fixed = dict(self._stored_calibs)
        assert spec is not None and dataset_dir is not None
        threading.Thread(
            target=self._run_processing,
            args=(board, spec, dataset_dir, extrinsics_only, fixed),
            daemon=True,
        ).start()

    def _run_processing(
        self,
        board: dict,
        spec: BoardSpec,
        dataset_dir: Path,
        extrinsics_only: bool,
        fixed: Dict[str, CameraCalib],
    ) -> None:
        def step(frac: float, stage: str) -> None:
            if self._cancel.is_set():
                raise InterruptedError()
            with self._lock:
                self._progress = (float(frac), stage)

        try:
            names = {
                s: c["name"]
                for s, c in board["cameras"].items()
                if c.get("enabled", True)
            }
            obs = load_dataset(
                dataset_dir,
                names,
                spec,
                progress=lambda f, st: step(0.45 * f, st),
            )
            rig = calibrate_rig(
                board,
                obs,
                spec,
                fixed_intrinsics=fixed if extrinsics_only else None,
                extrinsics_only=extrinsics_only,
                progress=lambda f, st: step(0.45 + 0.45 * f, st),
            )
            step(0.92, "Comparing against stored EEPROM calibration")
            sizes = {s: c.size for s, c in rig.cameras.items()}
            old_rig = rig_from_handler(self._device.readCalibration2(), board, sizes)
            res = build_report(rig, old_rig if old_rig.cameras else None, board, obs, spec)

            step(0.96, "Generating rectified stereo preview")
            rect_png = rectified_preview_png(rig, board, dataset_dir, obs)

            ts = datetime.now().strftime("%Y%m%d_%H%M%S")
            report_path = self._out / f"calibration_report_{ts}.json"
            report_path.write_text(json.dumps(res, indent=2) + "\n")
            if rect_png is not None:
                (dataset_dir / "rectified_preview.png").write_bytes(rect_png)

            with self._lock:
                if self._cancel.is_set():
                    return
                self._rig = rig
                self._obs = obs
                self._result = res
                self._depth_verification = None
                self._rectified_png = rect_png
                self._report_path = str(report_path)
                self._flashed = False
                self._phase = RESULTS
        except InterruptedError:
            with self._lock:
                self._phase = CAPTURE if self._capture.state() else SETUP
        except (CalibrationError, ValueError, RuntimeError, OSError) as e:
            with self._lock:
                self._message = str(e)
                self._message_ok = False
                self._phase = CAPTURE if self._capture.state() else SETUP

    def _do_cancel(self, _req: dict) -> Optional[str]:
        self._cancel.set()
        return None

    # ---- Results & Flash actions ----

    def _do_recapture(self, _req: dict) -> Optional[str]:
        if self._dir is None or self._spec is None:
            self._phase = SETUP
            return None
        if not self._capture.can_resume(self._dir):
            return "Start a new capture session to collect more views. This dataset was reprocessed from disk."
        self._capture.start(
            self._board,
            self._spec,
            board_fixed=bool(self._target.get("boardFixed", False)),
            extrinsics_only=(self._mode == "extrinsics_only"),
            dataset_dir=self._dir,
            resume=True,
        )
        self._phase = CAPTURE
        return None

    def _do_reset(self, _req: dict) -> Optional[str]:
        self._capture.stop()
        self._reset()
        return None

    def _do_flash(self, _req: dict) -> Optional[str]:
        if self._rig is None or self._result is None:
            return "No calibration result to flash."
        blockers = self._blockers()
        if blockers:
            return f"Cannot flash: {blockers[0]}"
        self._saving_calibration = True
        threading.Thread(
            target=self._save_calibration,
            args=(self._rig, self._board, self._board_info),
            daemon=True,
        ).start()
        return None

    def _save_calibration(self, rig: Rig, board: dict, board_info: Tuple[str, str]) -> None:
        backup_path = calib_path = None
        success = False
        message = "Calibration save failed."
        try:
            ts = datetime.now().strftime("%Y%m%d_%H%M%S")
            current = self._device.readCalibration2()
            backup = self._out / f"eeprom_backup_{ts}.json"
            current.eepromToJsonFile(str(backup))
            backup_path = str(backup)

            updated = apply_rig(current, rig, board, board_info)
            dev_id = self._device.getDeviceId() or "device"
            output = self._out / f"calibration_{dev_id}_{ts}.json"
            updated.eepromToJsonFile(str(output))
            calib_path = str(output)

            if self._args.dry_run:
                message = f"Saved calibration JSON to {output.name}. EEPROM was not written."
            else:
                if hasattr(self._device, "flashCalibration2"):
                    self._device.flashCalibration2(updated)
                else:
                    self._device.flashCalibration(updated)
                verify_flashed_calibration(self._device, current, updated, board)
                self._refresh_device_calibration()
                message = f"Flashed user calibration to EEPROM. Backup saved to {backup.name}."
            success = True
        except (OSError, RuntimeError, ValueError, TypeError) as e:
            message = f"Calibration save failed: {e}"
        finally:
            with self._lock:
                self._backup = backup_path
                self._calib_path = calib_path
                self._flashed = success
                self._message = message
                self._message_ok = success
                self._saving_calibration = False
