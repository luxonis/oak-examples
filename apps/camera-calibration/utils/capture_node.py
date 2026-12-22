"""Live ChArUco capture node, AF settle/lock monitor, coverage overlays, and dataset replay."""

import json
import math
import threading
import time
from collections import deque
from pathlib import Path
from typing import Callable, Deque, Dict, List, Optional, Tuple

import cv2
import depthai as dai
import numpy as np

from .charuco import BoardSpec, Detection, detect, make_detector, object_points, read_gray
from .guidance import (
    GRID,
    CaptureStats,
    Guidance,
    camera_cells,
    can_process,
    coverage,
    is_novel,
    is_ready,
    next_step,
    pair_cells,
    pair_stats,
    pose_bucket,
    pose_counts,
)

MOTION_PX = 2.0
STILL_GROUPS = 3
MIN_INTERVAL = 1.2  # seconds between automatic captures
MANUAL_TIMEOUT = 5.0  # seconds to wait for a steady view after Capture now
FULL_TIMEOUT = 3.0  # seconds to wait for full-resolution synced group
FAILED = "Capture failed — timed out waiting for full-resolution frames."

# Autofocus settle detection thresholds
AF_WARMUP_S = 0.45
AF_SETTLE_WINDOW_S = 1.1
AF_SETTLE_MIN_SAMPLES = 6
AF_SETTLE_TOLERANCE = 1  # max lens position jitter (steps) to consider settled
AF_TIMEOUT_S = 5.0

_FRAME = [dai.Node.DatatypeHierarchy(dai.DatatypeEnum.ImgFrame, True)]
Shot = Tuple[List[str], Dict[str, np.ndarray], Optional[str]]


def _gray(img: np.ndarray) -> np.ndarray:
    return img if img.ndim == 2 else cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)


def _bgr(img: np.ndarray) -> np.ndarray:
    return cv2.cvtColor(img, cv2.COLOR_GRAY2BGR) if img.ndim == 2 else img.copy()


def _nv12(bgr: np.ndarray) -> dai.ImgFrame:
    h, w = bgr.shape[:2]
    h, w = h - (h % 2), w - (w % 2)
    bgr = bgr[:h, :w]
    yuv = cv2.cvtColor(bgr, cv2.COLOR_BGR2YUV_I420)
    y = yuv[:h, :w]
    u = yuv[h : h + h // 4].reshape(h // 2, w // 2)
    v = yuv[h + h // 4 :].reshape(h // 2, w // 2)
    uv = np.empty((h // 2, w), dtype=np.uint8)
    uv[:, 0::2] = u
    uv[:, 1::2] = v
    nv12 = np.vstack((y, uv))
    frame = dai.ImgFrame()
    frame.setData(nv12.tobytes())
    frame.setWidth(w)
    frame.setHeight(h)
    frame.setType(dai.ImgFrame.Type.NV12)
    return frame


def _cells(corners: np.ndarray, size: Tuple[int, int]) -> np.ndarray:
    w, h = size
    mask = np.zeros((GRID, GRID), dtype=bool)
    xs = np.clip((corners[:, 0] * GRID / w).astype(int), 0, GRID - 1)
    ys = np.clip((corners[:, 1] * GRID / h).astype(int), 0, GRID - 1)
    mask[ys, xs] = True
    return mask


def _tilt(det: Detection, board, hfov: float) -> Optional[Tuple[float, float]]:
    """Approximate board yaw/pitch (deg) via solvePnP from nominal pinhole intrinsics."""
    w, h = det.size
    f = w / (2.0 * math.tan(math.radians(max(hfov, 10.0) / 2.0)))
    K = np.array([[f, 0.0, w / 2.0], [0.0, f, h / 2.0], [0.0, 0.0, 1.0]], dtype=np.float64)
    obj = object_points(board, det.ids).reshape(-1, 1, 3).astype(np.float64)
    img = det.corners.reshape(-1, 1, 2).astype(np.float64)
    ok, rvec, _ = cv2.solvePnP(obj, img, K, np.zeros(5))
    if not ok:
        return None
    R, _ = cv2.Rodrigues(rvec)
    n = R[:, 2]
    if n[2] < 0:
        n = -n
    yaw = math.degrees(math.atan2(float(n[0]), float(n[2])))
    pitch = math.degrees(math.atan2(float(n[1]), float(n[2])))
    return yaw, pitch


def _pairs(board_cfg: dict, enabled: List[str]) -> List[Tuple[str, str]]:
    out = []
    cams = board_cfg["cameras"]
    for s in enabled:
        to = cams[s].get("extrinsics", {}).get("to_cam")
        if to in enabled and to != s:
            out.append((s, to))
    return out


class CaptureNode(dai.node.ThreadedHostNode):
    """Streams live camera previews, handles AF settle/lock measurement, and captures full-res sets."""

    def __init__(self) -> None:
        super().__init__()
        self.live_input = self.createInput()
        # Drop stale previews while the capture loop waits for or writes a full-resolution set.
        self.live_input.setBlocking(False)
        self.live_input.setMaxSize(1)
        self.full_input = self.createInput()
        self._lock = threading.Lock()
        self._sockets: List[str] = []
        self._request_full: Callable[[List[str]], None] = lambda _: None
        self._control_queues: Dict[str, dai.InputQueue] = {}
        self._on_af_locked: Optional[Callable[[str, int], None]] = None

        # Capture state
        self._active = False
        self._stats: Optional[CaptureStats] = None
        self._hfov: Dict[str, float] = {}
        self._board = None
        self._detector = None
        self._spec: Optional[BoardSpec] = None
        self._dir: Optional[Path] = None
        self._records: List[dict] = []
        self._previous: Dict[str, Tuple[np.ndarray, np.ndarray]] = {}
        self._latest_live: Dict[str, np.ndarray] = {}
        self._latest_live_at = 0.0
        self._still = 0
        self._still_groups = STILL_GROUPS
        self._motion_threshold = MOTION_PX
        self._last_set = 0.0
        self._auto = True
        self._manual_until = 0.0
        self._saving = False
        self._view: Optional[str] = None
        self._message = ""

        # Autofocus measurement state per socket
        self._af_sockets: set = set()
        self._af_status: Dict[str, str] = {}  # 'idle' | 'measuring' | 'locked'
        self._af_live_pos: Dict[str, Optional[int]] = {}
        self._af_locked_pos: Dict[str, Optional[int]] = {}
        self._af_started: Dict[str, float] = {}
        self._af_history: Dict[str, Deque[Tuple[float, int]]] = {}
        self.previews: Dict[str, dai.Node.Output] = {}

    def build(
        self,
        live_out: dai.Node.Output,
        full_out: dai.Node.Output,
        sockets: List[str],
        request_full: Callable[[List[str]], None],
        control_queues: Optional[Dict[str, dai.InputQueue]] = None,
        af_sockets: Optional[List[str]] = None,
        on_af_locked: Optional[Callable[[str, int], None]] = None,
        preview_fps: float = 6.0,
    ) -> "CaptureNode":
        live_out.link(self.live_input)
        full_out.link(self.full_input)
        self._sockets = list(sockets)
        self._request_full = request_full
        self._control_queues = dict(control_queues or {})
        self._af_sockets = set(af_sockets or [])
        self._on_af_locked = on_af_locked
        self._still_groups = max(STILL_GROUPS, math.ceil(preview_fps * 0.5))
        self._motion_threshold = MOTION_PX * min(1.0, 6.0 / preview_fps)
        for s in self._af_sockets:
            self._af_status[s] = "idle"
            self._af_live_pos[s] = None
            self._af_locked_pos[s] = None
            self._af_history[s] = deque(maxlen=60)
        self.previews = {
            s: self.createOutput(name=s, possibleDatatypes=_FRAME) for s in self._sockets
        }
        return self

    # ---- Autofocus measurement & locking ----

    def start_af_measure(self, sockets: List[str]) -> Optional[str]:
        targets = [s for s in sockets if s in self._af_sockets and s in self._control_queues]
        if not targets:
            return "No autofocus cameras selected."
        now = time.monotonic()
        with self._lock:
            for s in targets:
                self._af_status[s] = "measuring"
                self._af_started[s] = now
                self._af_history[s].clear()
                ctrl = dai.CameraControl()
                ctrl.setAutoFocusMode(dai.CameraControl.AutoFocusMode.AUTO)
                ctrl.setAutoFocusTrigger()
                self._control_queues[s].send(ctrl)
        return None

    def lock_focus(self, socket: str, position: int) -> None:
        pos = max(0, min(255, int(position)))
        with self._lock:
            if socket in self._control_queues:
                ctrl = dai.CameraControl()
                ctrl.setManualFocus(pos)
                self._control_queues[socket].send(ctrl)
            if socket in self._af_sockets:
                self._af_status[socket] = "locked"
                self._af_locked_pos[socket] = pos
                self._af_history[socket].clear()

    def af_state(self) -> Dict[str, dict]:
        with self._lock:
            return {
                s: {
                    "status": self._af_status.get(s, "idle"),
                    "livePosition": self._af_live_pos.get(s),
                    "lockedPosition": self._af_locked_pos.get(s),
                }
                for s in sorted(self._af_sockets)
            }

    def _update_af(self, socket: str, lens_pos: int) -> None:
        if socket not in self._af_sockets:
            return
        if not (0 <= lens_pos <= 255):
            return
        now = time.monotonic()
        locked_value: Optional[int] = None
        with self._lock:
            self._af_live_pos[socket] = lens_pos
            if self._af_status.get(socket) != "measuring":
                return
            started = self._af_started.get(socket, now)
            elapsed = now - started
            if elapsed < AF_WARMUP_S:
                return
            hist = self._af_history[socket]
            hist.append((now, lens_pos))
            # Check if settled over AF_SETTLE_WINDOW_S
            recent = [p for t, p in hist if now - t <= AF_SETTLE_WINDOW_S]
            span = hist[-1][0] - hist[0][0] if len(hist) >= 2 else 0.0
            if (
                len(recent) >= AF_SETTLE_MIN_SAMPLES
                and span >= AF_SETTLE_WINDOW_S
                and (max(recent) - min(recent)) <= AF_SETTLE_TOLERANCE
            ):
                locked_value = int(round(float(np.median(recent))))
            elif elapsed >= AF_TIMEOUT_S and len(hist) > 0:
                tail = [p for _, p in list(hist)[-5:]]
                locked_value = int(round(float(np.median(tail))))

            if locked_value is not None:
                self._af_status[socket] = "locked"
                self._af_locked_pos[socket] = locked_value
                if socket in self._control_queues:
                    ctrl = dai.CameraControl()
                    ctrl.setManualFocus(locked_value)
                    self._control_queues[socket].send(ctrl)

        if locked_value is not None and self._on_af_locked is not None:
            self._on_af_locked(socket, locked_value)

    # ---- Capture lifecycle ----

    def can_resume(self, dataset_dir: Optional[Path]) -> bool:
        with self._lock:
            return self._stats is not None and dataset_dir is not None and self._dir == dataset_dir

    def start(
        self,
        board_cfg: dict,
        spec: BoardSpec,
        board_fixed: bool,
        extrinsics_only: bool,
        dataset_dir: Path,
        resume: bool = False,
    ) -> None:
        cameras = board_cfg["cameras"]
        enabled = [s for s in self._sockets if cameras.get(s, {}).get("enabled", True)]
        board, detector = make_detector(spec)
        with self._lock:
            self._spec = spec
            if not resume or self._stats is None or self._dir != Path(dataset_dir):
                self._stats = CaptureStats(
                    {s: cameras[s]["name"] for s in enabled},
                    _pairs(board_cfg, enabled),
                    board_fixed=board_fixed,
                    extrinsics_only=extrinsics_only,
                )
                self._records = []
                self._dir = Path(dataset_dir)
                self._dir.mkdir(parents=True, exist_ok=True)
                self._write_sets()
            else:
                self._stats.board_fixed = board_fixed
                self._stats.extrinsics_only = extrinsics_only
            self._hfov = {s: float(cameras[s]["hfov"]) for s in enabled}
            self._board, self._detector = board, detector
            self._previous = {}
            self._still, self._last_set = 0, 0.0
            self._auto, self._manual_until, self._saving, self._view = True, 0.0, False, None
            self._message = ""
            self._active = True

    def stop(self) -> None:
        with self._lock:
            self._active = False

    def action(self, name: str, value=None) -> bool:
        with self._lock:
            if not self._active or self._stats is None:
                return False
            if name == "set_auto":
                self._auto = bool(value)
                return True
            if name == "capture":
                if self._saving:
                    return False
                self._manual_until = time.monotonic() + MANUAL_TIMEOUT
                self._message = ""
                return True
            if name == "undo_set":
                if self._saving or not self._records:
                    return False
                rec = self._records.pop()
                self._stats.undo()
                if self._dir is not None:
                    for cam_name, fname in rec.get("files", {}).items():
                        (self._dir / cam_name / fname).unlink(missing_ok=True)
                self._write_sets()
                self._message = ""
                return True
            if name == "set_view":
                valid = {p.key for p in pair_stats(self._stats)}
                if value is None or value in valid:
                    self._view = value
                    return True
                return False
        return False

    def state(self) -> dict:
        with self._lock:
            stats = self._stats
            if stats is None:
                return {}
            g = next_step(stats)
            pstats = pair_stats(stats)
            pcounts = pose_counts(stats)
            return {
                "sets": len(stats.sets),
                "auto": self._auto,
                "ready": is_ready(stats),
                "canProcess": can_process(stats),
                "saving": self._saving,
                "manualPending": self._manual_until > time.monotonic(),
                "moving": stats.moving,
                "grid": GRID,
                "guidance": {"text": g.text, "camera": g.camera},
                "cameras": {
                    s: {
                        "coverage": coverage(camera_cells(stats, s)),
                        "detected": s in stats.live,
                        "corners": len(self._previous[s][0]) if s in self._previous else 0,
                        "sets": sum(1 for st in stats.sets if s in st),
                    }
                    for s in stats.names
                },
                "pairs": [
                    {
                        "key": p.key,
                        "a": p.a,
                        "b": p.b,
                        "shared": p.shared,
                        "need": p.need,
                        "coverageA": p.coverage_a,
                        "coverageB": p.coverage_b,
                        "ok": p.ok,
                    }
                    for p in pstats
                ],
                "view": self._view,
                "poses": {
                    b: {"have": pcounts[b], "need": need}
                    for b, need in stats.bucket_targets.items()
                },
                "message": self._message,
            }

    # ---- Main processing loop ----

    def latest_stereo(self, left: str, right: str) -> Optional[Tuple[float, Tuple[np.ndarray, np.ndarray]]]:
        with self._lock:
            if time.monotonic() - self._latest_live_at > 2.0:
                return None
            if left not in self._latest_live or right not in self._latest_live:
                return None
            return self._latest_live_at, (self._latest_live[left], self._latest_live[right])

    def run(self) -> None:
        while self.isRunning():
            group = self.live_input.tryGet()
            if group is None:
                time.sleep(0.01)
                continue
            frames: Dict[str, np.ndarray] = {}
            for name in group.getMessageNames():
                msg = group[name]
                if isinstance(msg, dai.ImgFrame):
                    if name in self._af_sockets:
                        try:
                            self._update_af(name, int(msg.getLensPosition()))
                        except RuntimeError:
                            pass
                    frames[name] = msg.getCvFrame()
            with self._lock:
                self._latest_live = frames
                self._latest_live_at = time.monotonic()
            previews, shot = self._on_live(frames)
            for socket, img in previews.items():
                if socket in self.previews:
                    self.previews[socket].send(_nv12(img))
            if shot is not None:
                self._capture(shot)

    def _on_live(
        self, frames: Dict[str, np.ndarray]
    ) -> Tuple[Dict[str, np.ndarray], Optional[Shot]]:
        with self._lock:
            active = self._active
            stats = self._stats
            af_status = dict(self._af_status)
            af_live = dict(self._af_live_pos)
            af_locked = dict(self._af_locked_pos)

        if not active or stats is None:
            # In Setup / Results: pass clean live previews with optional AF focus badge.
            out: Dict[str, np.ndarray] = {}
            for s, img in frames.items():
                vis = _bgr(img)
                if s in af_status:
                    st = af_status[s]
                    pos = af_live.get(s)
                    badge = (
                        f"AF focusing... ({pos})"
                        if st == "measuring"
                        else f"Focus locked: {af_locked.get(s)}"
                        if st == "locked"
                        else f"Focus: {pos if pos is not None else '-'}"
                    )
                    color = (0, 200, 255) if st == "measuring" else (80, 220, 100) if st == "locked" else (220, 220, 220)
                    cv2.rectangle(vis, (8, 8), (245, 36), (20, 20, 20), -1)
                    cv2.putText(vis, badge, (14, 28), cv2.FONT_HERSHEY_SIMPLEX, 0.55, color, 1, cv2.LINE_AA)
                out[s] = vis
            return out, None

        views: Dict[str, Tuple[Detection, np.ndarray]] = {}
        tilts: Dict[str, Tuple[float, float]] = {}
        for s in stats.names:
            if s not in frames:
                continue
            det = detect(_gray(frames[s]), self._detector, refine=False)
            if det is not None:
                views[s] = (det, _cells(det.corners, det.size))
                tilt = _tilt(det, self._board, self._hfov[s])
                if tilt is not None:
                    tilts[s] = tilt

        motion = max((self._motion(s, d) for s, (d, _) in views.items()), default=math.inf)
        with self._lock:
            self._previous = {s: (d.ids, d.corners) for s, (d, _) in views.items()}
            self._still = self._still + 1 if motion < self._motion_threshold else 0
            stats.live = {s: m for s, (_, m) in views.items()}
            stats.area = {
                s: float(cv2.contourArea(cv2.convexHull(d.corners))) / (d.size[0] * d.size[1])
                for s, (d, _) in views.items()
            }
            stats.live_bucket = next(
                (pose_bucket(*tilts[s]) for s in stats.names if s in tilts), None
            )
            stats.moving = bool(views) and self._still < self._still_groups
            need = min(2, len(stats.names))
            now = time.monotonic()
            manual = self._manual_until > now
            if self._manual_until and not manual:
                self._manual_until = 0.0
                self._message = (
                    "Capture timed out. Bring the target into view of "
                    f"{'at least two cameras' if need == 2 else 'the camera'} and hold still."
                )
            shot: Optional[Shot] = None
            if (
                self._active
                and not self._saving
                and len(views) >= need
                and self._still >= self._still_groups
                and (
                    manual
                    or (
                        self._auto
                        and now - self._last_set >= MIN_INTERVAL
                        and is_novel(stats)
                    )
                )
            ):
                self._manual_until = 0.0
                shot = (list(views), dict(stats.live), stats.live_bucket)
            guidance = next_step(stats)
            drawn = {
                s: self._draw(s, frames[s], views.get(s), guidance)
                for s in frames
            }
        return drawn, shot

    def _motion(self, socket: str, det: Detection) -> float:
        ids, corners = self._previous.get(socket, (np.empty(0, np.int32), None))
        if corners is None:
            return math.inf
        _, now, before = np.intersect1d(det.ids, ids, return_indices=True)
        if not len(now):
            return math.inf
        return float(np.linalg.norm(det.corners[now] - corners[before], axis=1).mean())

    def _view_mask(self, socket: str) -> np.ndarray:
        stats = self._stats
        assert stats is not None
        if self._view:
            a, b = self._view.split("-")
            if socket in (a, b):
                return pair_cells(stats, a, b, socket)
        return camera_cells(stats, socket)

    def _draw(
        self,
        socket: str,
        img: np.ndarray,
        view: Optional[Tuple[Detection, np.ndarray]],
        guidance: Guidance,
    ) -> np.ndarray:
        vis = _bgr(img)
        stats = self._stats
        if stats is None or socket not in stats.names:
            return vis
        h, w = vis.shape[:2]
        mask = self._view_mask(socket)
        overlay = vis.copy()
        cw, ch = w / GRID, h / GRID
        for r in range(GRID):
            for c in range(GRID):
                x0, y0 = int(c * cw), int(r * ch)
                x1, y1 = int((c + 1) * cw), int((r + 1) * ch)
                if mask[r, c]:
                    cv2.rectangle(overlay, (x0, y0), (x1, y1), (60, 200, 80), -1)
        if guidance.camera == socket and guidance.target_cells:
            for r, c in guidance.target_cells:
                x0, y0 = int(c * cw), int(r * ch)
                x1, y1 = int((c + 1) * cw), int((r + 1) * ch)
                cv2.rectangle(overlay, (x0, y0), (x1, y1), (0, 180, 255), -1)
        cv2.addWeighted(overlay, 0.28, vis, 0.72, 0.0, vis)

        # Draw subtle grid lines
        for i in range(1, GRID):
            cv2.line(vis, (int(i * cw), 0), (int(i * cw), h), (120, 120, 120), 1)
            cv2.line(vis, (0, int(i * ch)), (w, int(i * ch)), (120, 120, 120), 1)

        if view is not None:
            det, _ = view
            hull = cv2.convexHull(np.rint(det.corners).astype(np.int32))
            cv2.polylines(vis, [hull], True, (10, 25, 16), 5, cv2.LINE_AA)
            cv2.polylines(vis, [hull], True, (0, 255, 145), 2, cv2.LINE_AA)
            for pt in det.corners:
                center = (int(pt[0]), int(pt[1]))
                cv2.circle(vis, center, 5, (10, 25, 16), -1, cv2.LINE_AA)
                cv2.circle(vis, center, 3, (0, 255, 145), -1, cv2.LINE_AA)
        text = f"{stats.names[socket]}  |  "
        text += f"{len(view[0].ids)} corners" if view is not None else "Target out of view"
        font = cv2.FONT_HERSHEY_SIMPLEX
        width, _ = cv2.getTextSize(text, font, 0.6, 2)[0]
        cv2.rectangle(vis, (8, 8), (min(width + 24, w - 1), 38), (20, 25, 30), -1)
        color = (105, 255, 180) if view is not None else (140, 217, 255)
        cv2.putText(vis, text, (16, 29), font, 0.6, color, 2, cv2.LINE_AA)
        return vis

    def _capture(self, shot: Shot) -> None:
        sockets, masks, bucket = shot
        with self._lock:
            self._saving = True
            self._message = ""
            stats = self._stats
            dataset_dir = self._dir
        try:
            # Drain any stale full-res messages before requesting a fresh shot.
            while self.full_input.tryGet() is not None:
                pass
            group = None
            for _ in range(2):
                self._request_full(sockets)
                deadline = time.monotonic() + FULL_TIMEOUT
                while time.monotonic() < deadline and self.isRunning():
                    group = self.full_input.tryGet()
                    if group is not None:
                        break
                    time.sleep(0.02)
                if group is not None:
                    break
            if group is None or stats is None or dataset_dir is None:
                with self._lock:
                    self._message = FAILED
                return

            idx = len(self._records)
            fname = f"p{idx:03d}.png"
            saved_files: Dict[str, str] = {}
            saved_masks: Dict[str, np.ndarray] = {}
            for s in sockets:
                if s not in group.getMessageNames():
                    continue
                cam_name = stats.names[s]
                out_dir = dataset_dir / cam_name
                out_dir.mkdir(parents=True, exist_ok=True)
                frame = group[s].getCvFrame()
                cv2.imwrite(str(out_dir / fname), frame)
                saved_files[cam_name] = fname
                saved_masks[s] = masks[s]

            if not saved_masks:
                with self._lock:
                    self._message = FAILED
                return

            with self._lock:
                stats.add(saved_masks, bucket)
                self._records.append(
                    {
                        "index": idx,
                        "cameras": list(saved_masks.keys()),
                        "files": saved_files,
                        "bucket": bucket,
                        "timestamp": time.time(),
                    }
                )
                self._last_set = time.monotonic()
                self._still = 0
                self._write_sets()
        finally:
            with self._lock:
                self._saving = False

    def _write_sets(self) -> None:
        if self._dir is None or self._spec is None:
            return
        (self._dir / "sets.json").write_text(
            json.dumps({"charuco": self._spec.to_dict(), "sets": self._records}, indent=2) + "\n"
        )


def _live_size(img: np.ndarray, max_w: int = 640) -> np.ndarray:
    h, w = img.shape[:2]
    if w <= max_w:
        return img
    nh = round(h * max_w / w / 2) * 2
    return cv2.resize(img, (max_w, nh), interpolation=cv2.INTER_AREA)


class DatasetReplay(dai.node.ThreadedHostNode):
    """Replay a saved dataset directory into CaptureNode for offline testing without hardware."""

    def __init__(self) -> None:
        super().__init__()
        self.live_out = self.createOutput()
        self.full_out = self.createOutput()
        self._sets: List[Dict[str, Path]] = []
        self._fps = 6.0
        self._set_seconds = 5.0
        self._idx = 0
        self._full_req = threading.Event()

    def build(
        self,
        dataset_dir: Path,
        names: Dict[str, str],
        fps: float = 6.0,
        set_seconds: float = 5.0,
    ) -> "DatasetReplay":
        self._fps = fps
        self._set_seconds = set_seconds
        by_key: Dict[str, Dict[str, Path]] = {}
        for socket, cam_name in names.items():
            for p in sorted((dataset_dir / cam_name).glob("*.png")):
                key = p.stem.removeprefix(cam_name + "_")
                by_key.setdefault(key, {})[socket] = p
        self._sets = [by_key[k] for k in sorted(by_key)]
        return self

    def request_full(self, _sockets: List[str]) -> None:
        self._full_req.set()

    def run(self) -> None:
        if not self._sets:
            return
        period = 1.0 / max(self._fps, 1.0)
        start = time.monotonic()
        while self.isRunning():
            self._idx = int((time.monotonic() - start) / self._set_seconds) % len(self._sets)
            cur = self._sets[self._idx]
            group = dai.MessageGroup()
            for s, path in cur.items():
                img = read_gray(path)
                if img is not None:
                    group[s] = _nv12(_bgr(_live_size(img)))
            self.live_out.send(group)
            if self._full_req.is_set():
                self._full_req.clear()
                fgroup = dai.MessageGroup()
                for s, path in cur.items():
                    img = read_gray(path)
                    if img is not None:
                        fgroup[s] = _nv12(_bgr(img))
                self.full_out.send(fgroup)
            time.sleep(period)
