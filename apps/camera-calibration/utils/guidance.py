"""Capture coverage bookkeeping and live user guidance. Pure numpy (no depthai or OpenCV).

Everything is derived from `CaptureStats.sets`, so undoing a set is a pop and cannot leave stale state.
"""

from dataclasses import dataclass, field
from typing import Dict, List, Optional, Tuple

import numpy as np

GRID = 12
CELLS = GRID * GRID
CAMERA_COVERAGE_FULL = 0.70
CAMERA_COVERAGE_EXTRINSICS = 0.50
PAIR_COVERAGE = 0.50
PAIR_SETS_FULL = 12
PAIR_SETS_EXTRINSICS = 8
MIN_SETS = 5  # hard minimum sets per camera/pair to allow processing
NEW_CELLS = 3  # cells a set must add to count as novel for auto-capture
BUCKETS_FULL = {"frontal": 4, "left": 2, "right": 2, "up": 2, "down": 2}
BUCKETS_EXTRINSICS = {"frontal": 3, "left": 1, "right": 1, "up": 1, "down": 1}
CLOSE_AREA = 0.25

Mask = np.ndarray  # (GRID, GRID) bool
_WHERE = {
    (0, 0): "top-left",
    (0, 1): "top",
    (0, 2): "top-right",
    (1, 0): "left",
    (1, 1): "center",
    (1, 2): "right",
    (2, 0): "bottom-left",
    (2, 1): "bottom",
    (2, 2): "bottom-right",
}
_TILT = {
    "left": "Tilt the board about 30 deg to the left.",
    "right": "Tilt the board about 30 deg to the right.",
    "up": "Tilt the board about 30 deg up.",
    "down": "Tilt the board about 30 deg down.",
    "frontal": "Face the board straight at the camera.",
}
_TILT_FIXED = {
    "left": "Tilt the camera about 30 deg to the right so the board looks angled left.",
    "right": "Tilt the camera about 30 deg to the left so the board looks angled right.",
    "up": "Tilt the camera down about 30 deg so the board looks angled up.",
    "down": "Tilt the camera up about 30 deg so the board looks angled down.",
    "frontal": "Face the camera straight at the target.",
}


@dataclass
class CaptureStats:
    names: Dict[str, str]  # enabled socket -> camera name
    pairs: List[Tuple[str, str]]
    board_fixed: bool = False
    extrinsics_only: bool = False
    sets: List[Dict[str, Mask]] = field(default_factory=list)
    buckets: List[Optional[str]] = field(default_factory=list)
    live: Dict[str, Mask] = field(default_factory=dict)
    area: Dict[str, float] = field(default_factory=dict)
    live_bucket: Optional[str] = None
    moving: bool = False

    @property
    def camera_coverage_target(self) -> float:
        return CAMERA_COVERAGE_EXTRINSICS if self.extrinsics_only else CAMERA_COVERAGE_FULL

    @property
    def pair_sets_target(self) -> int:
        return PAIR_SETS_EXTRINSICS if self.extrinsics_only else PAIR_SETS_FULL

    @property
    def bucket_targets(self) -> Dict[str, int]:
        return BUCKETS_EXTRINSICS if self.extrinsics_only else BUCKETS_FULL

    def add(self, masks: Dict[str, Mask], bucket: Optional[str]) -> None:
        self.sets.append(masks)
        self.buckets.append(bucket)

    def undo(self) -> None:
        self.sets.pop()
        self.buckets.pop()


@dataclass
class PairStat:
    key: str
    a: str
    b: str
    shared: int
    need: int
    coverage_a: float
    coverage_b: float
    ok: bool


@dataclass
class Guidance:
    text: str
    camera: Optional[str] = None
    target_cells: List[Tuple[int, int]] = field(default_factory=list)


def pose_bucket(yaw: float, pitch: float) -> Optional[str]:
    """Bucket of a board tilt in degrees."""
    if max(abs(yaw), abs(pitch)) < 12:
        return "frontal"
    if max(abs(yaw), abs(pitch)) < 20:
        return None
    if abs(yaw) >= abs(pitch):
        return "right" if yaw > 0 else "left"
    return "down" if pitch > 0 else "up"


def cells_of(masks: List[Mask]) -> Mask:
    return np.any(masks, axis=0) if masks else np.zeros((GRID, GRID), bool)


def camera_cells(stats: CaptureStats, socket: str) -> Mask:
    return cells_of([s[socket] for s in stats.sets if socket in s])


def shared_sets(stats: CaptureStats, a: str, b: str) -> List[Dict[str, Mask]]:
    return [s for s in stats.sets if a in s and b in s]


def pair_cells(stats: CaptureStats, a: str, b: str, of: str) -> Mask:
    """Cells of camera `of` (a or b) covered by sets both cameras saw."""
    return cells_of([s[of] for s in shared_sets(stats, a, b)])


def coverage(mask: Mask) -> float:
    return float(mask.sum()) / CELLS


def pose_counts(stats: CaptureStats) -> Dict[str, int]:
    return {b: stats.buckets.count(b) for b in stats.bucket_targets}


def pair_stats(stats: CaptureStats) -> List[PairStat]:
    out = []
    need = stats.pair_sets_target
    for a, b in stats.pairs:
        shared = len(shared_sets(stats, a, b))
        ca, cb = (coverage(pair_cells(stats, a, b, s)) for s in (a, b))
        out.append(
            PairStat(
                f"{a}-{b}",
                a,
                b,
                shared,
                need,
                ca,
                cb,
                shared >= need and ca >= PAIR_COVERAGE and cb >= PAIR_COVERAGE,
            )
        )
    return out


def _unmet(stats: CaptureStats) -> List[str]:
    have = pose_counts(stats)
    return [b for b, need in stats.bucket_targets.items() if have[b] < need]


def is_ready(stats: CaptureStats) -> bool:
    """True when all cameras, pairs, and pose buckets meet their targets."""
    cam_target = stats.camera_coverage_target
    return (
        all(coverage(camera_cells(stats, s)) >= cam_target for s in stats.names)
        and all(p.ok for p in pair_stats(stats))
        and not _unmet(stats)
    )


def can_process(stats: CaptureStats) -> bool:
    """Minimum sets needed to attempt calibration (even before full coverage)."""
    cams_ok = all(sum(1 for s in stats.sets if cam in s) >= MIN_SETS for cam in stats.names)
    pairs_ok = all(len(shared_sets(stats, a, b)) >= MIN_SETS for a, b in stats.pairs)
    return cams_ok and pairs_ok


def is_novel(stats: CaptureStats) -> bool:
    """True when the current live frame adds meaningful coverage or a needed pose/pair."""
    if not stats.live:
        return False
    if stats.live_bucket in _unmet(stats):
        return True
    for s, mask in stats.live.items():
        if int((mask & ~camera_cells(stats, s)).sum()) >= NEW_CELLS:
            return True
    for p in pair_stats(stats):
        if p.a in stats.live and p.b in stats.live and not p.ok:
            if p.shared < p.need:
                return True
            if any(
                int((stats.live[s] & ~pair_cells(stats, p.a, p.b, s)).sum()) >= NEW_CELLS
                for s in (p.a, p.b)
            ):
                return True
    return False


def _emptiest_region(mask: Mask) -> Tuple[str, List[Tuple[int, int]]]:
    """Find the 4x4 region of the 12x12 grid with the most uncovered cells."""
    best, best_pos = -1, (1, 1)
    step = GRID // 3
    for r in range(3):
        for c in range(3):
            uncovered = int((~mask[r * step : (r + 1) * step, c * step : (c + 1) * step]).sum())
            if uncovered > best:
                best, best_pos = uncovered, (r, c)
    r, c = best_pos
    cells = [
        (rr, cc)
        for rr in range(r * step, (r + 1) * step)
        for cc in range(c * step, (c + 1) * step)
        if not mask[rr, cc]
    ]
    return _WHERE[best_pos], cells


def next_step(stats: CaptureStats) -> Guidance:
    """One actionable sentence telling the user what to do next."""
    if is_ready(stats):
        return Guidance("Coverage complete. Press Process to calibrate.")
    if not stats.live:
        verb = "Point the camera at the target." if stats.board_fixed else "Show the ChArUco board to the cameras."
        return Guidance(verb)
    if len(stats.live) == 1 and len(stats.names) > 1:
        return Guidance("Bring the target into view of at least two cameras.")
    if stats.moving:
        return Guidance("Hold still for capture...")
    if is_novel(stats):
        return Guidance("Good view. Hold steady for capture.")

    # Priority 1: shared pair coverage / counts
    for p in pair_stats(stats):
        if not p.ok:
            na, nb = stats.names[p.a], stats.names[p.b]
            if p.a not in stats.live or p.b not in stats.live:
                return Guidance(f"Show the target to both {na} and {nb} together.")
            weak = p.a if p.coverage_a <= p.coverage_b else p.b
            where, cells = _emptiest_region(pair_cells(stats, p.a, p.b, weak))
            move = "Aim" if stats.board_fixed else "Move the board toward"
            return Guidance(
                f"{move} the {where} of {stats.names[weak]} (keeping {na} and {nb} seeing it).",
                camera=weak,
                target_cells=cells,
            )

    # Priority 2: per-camera coverage
    cam_target = stats.camera_coverage_target
    weak_cams = sorted(stats.names, key=lambda s: coverage(camera_cells(stats, s)))
    for s in weak_cams:
        mask = camera_cells(stats, s)
        if coverage(mask) < cam_target:
            if stats.area.get(s, 1.0) < CLOSE_AREA:
                verb = "Move the camera closer to the target" if stats.board_fixed else "Move the board closer to"
                return Guidance(f"{verb} ({stats.names[s]}).", camera=s)
            where, cells = _emptiest_region(mask)
            verb = "Aim so the target is in" if stats.board_fixed else "Move the board to"
            return Guidance(f"{verb} the {where} of {stats.names[s]}.", camera=s, target_cells=cells)

    # Priority 3: pose tilt buckets
    unmet = _unmet(stats)
    if unmet:
        table = _TILT_FIXED if stats.board_fixed else _TILT
        return Guidance(table[unmet[0]])

    return Guidance("Move to a new angle or position.")


if __name__ == "__main__":
    s = CaptureStats({"CAM_B": "left", "CAM_C": "right"}, [("CAM_B", "CAM_C")])
    assert not can_process(s) and not is_ready(s)
    full = np.ones((GRID, GRID), bool)
    for bucket in ["frontal"] * 4 + ["left"] * 2 + ["right"] * 2 + ["up"] * 2 + ["down"] * 2:
        s.add({"CAM_B": full, "CAM_C": full}, bucket)
    assert can_process(s) and is_ready(s)
    s.undo()
    s.add({"CAM_B": full, "CAM_C": full}, "frontal")
    s.live = {"CAM_B": full, "CAM_C": full}
    assert not is_ready(s) and "Tilt" in next_step(s).text, next_step(s).text
    print("guidance self-check ok")
