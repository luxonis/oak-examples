"""ChArUco target definitions, detection, rendering, and dataset loading.

Pure OpenCV/numpy (no depthai). Supports all depthai calibrate.py ChArUco presets
(using OpenCV's legacy pattern layout, which matches depthai's printed & monitor boards)
as well as arbitrary custom ChArUco boards.
"""

from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Dict, List, Optional, Tuple

import cv2
import numpy as np

MIN_CORNERS = 6
MARKER_RATIO = 0.75
_SUBPIX = (cv2.TERM_CRITERIA_EPS + cv2.TERM_CRITERIA_MAX_ITER, 30, 1e-3)

DICTIONARIES: List[str] = [
    "DICT_4X4_50",
    "DICT_4X4_100",
    "DICT_4X4_250",
    "DICT_4X4_1000",
    "DICT_5X5_50",
    "DICT_5X5_100",
    "DICT_5X5_250",
    "DICT_5X5_1000",
    "DICT_6X6_50",
    "DICT_6X6_100",
    "DICT_6X6_250",
    "DICT_6X6_1000",
]

# Preset depthai calibrate.py boards: id -> (squares_x, squares_y, default_square_cm, kind, label)
PRESET_BOARDS: Dict[str, Tuple[int, int, float, str, str]] = {
    "charuco_11x8": (11, 8, 3.0, "printed", "ChArUco 11x8 (printed)"),
    "charuco_24inch_13x7": (13, 7, 3.8, "screen", "ChArUco 13x7 (24\" monitor)"),
    "charuco_28inch_15x8": (15, 8, 3.8, "screen", "ChArUco 15x8 (28\" monitor)"),
    "charuco_32inch_17x9": (17, 9, 3.8, "screen", "ChArUco 17x9 (32\" monitor)"),
    "charuco_36inch_19x11": (19, 11, 3.8, "screen", "ChArUco 19x11 (36\" monitor)"),
    "charuco_42inch_22x12": (22, 12, 3.8, "screen", "ChArUco 22x12 (42\" monitor)"),
    "charuco_50inch_27x15": (27, 15, 3.8, "screen", "ChArUco 27x15 (50\" monitor)"),
    "charuco_55inch_30x17": (30, 17, 3.8, "screen", "ChArUco 30x17 (55\" monitor)"),
    "charuco_65inch_35x20": (35, 20, 3.8, "screen", "ChArUco 35x20 (65\" monitor)"),
    "charuco_75inch_41x23": (41, 23, 3.8, "screen", "ChArUco 41x23 (75\" monitor)"),
}


def preset_list() -> List[dict]:
    return [
        {
            "id": key,
            "squaresX": sx,
            "squaresY": sy,
            "defaultSquareCm": sq,
            "kind": kind,
            "label": label,
            "dictionary": "DICT_4X4_1000",
            "legacyPattern": True,
        }
        for key, (sx, sy, sq, kind, label) in PRESET_BOARDS.items()
    ]


@dataclass(frozen=True)
class BoardSpec:
    squares_x: int
    squares_y: int
    square_cm: float
    marker_cm: float
    dictionary: str = "DICT_4X4_1000"
    legacy_pattern: bool = True

    def problem(self) -> Optional[str]:
        if self.squares_x < 3 or self.squares_y < 3:
            return "Board needs at least 3x3 squares."
        if self.square_cm <= 0 or self.marker_cm <= 0:
            return "Square and marker sizes must be positive."
        if self.marker_cm >= self.square_cm:
            return "Marker size must be smaller than square size."
        if self.dictionary not in DICTIONARIES:
            return f"Unknown ArUco dictionary '{self.dictionary}'."
        have = int(self.dictionary.rsplit("_", 1)[1])
        need = self.squares_x * self.squares_y // 2
        if need > have:
            return f"The board needs {need} markers, {self.dictionary} has {have}."
        return None

    def to_dict(self) -> dict:
        return {
            "squaresX": self.squares_x,
            "squaresY": self.squares_y,
            "squareCm": self.square_cm,
            "markerCm": self.marker_cm,
            "dictionary": self.dictionary,
            "legacyPattern": self.legacy_pattern,
        }

    @classmethod
    def from_dict(cls, data: dict) -> "BoardSpec":
        spec = cls(
            squares_x=int(data["squaresX"]),
            squares_y=int(data["squaresY"]),
            square_cm=float(data["squareCm"]),
            marker_cm=float(data["markerCm"]),
            dictionary=str(data.get("dictionary", "DICT_4X4_1000")),
            legacy_pattern=bool(data.get("legacyPattern", True)),
        )
        err = spec.problem()
        if err:
            raise ValueError(err)
        return spec


@dataclass
class Detection:
    corners: np.ndarray  # (N, 2) float32 px
    ids: np.ndarray  # (N,) int32
    size: Tuple[int, int]  # (w, h)


Observations = Dict[str, Dict[str, Detection]]  # socket -> set key -> Detection


def make_board(spec: BoardSpec) -> cv2.aruco.CharucoBoard:
    dictionary = cv2.aruco.getPredefinedDictionary(getattr(cv2.aruco, spec.dictionary))
    board = cv2.aruco.CharucoBoard(
        (spec.squares_x, spec.squares_y),
        spec.square_cm,
        spec.marker_cm,
        dictionary,
    )
    if spec.legacy_pattern and hasattr(board, "setLegacyPattern"):
        board.setLegacyPattern(True)
    return board


def make_detector(spec: BoardSpec) -> Tuple[cv2.aruco.CharucoBoard, cv2.aruco.CharucoDetector]:
    board = make_board(spec)
    return board, cv2.aruco.CharucoDetector(board)


def detect(
    gray: np.ndarray, detector: cv2.aruco.CharucoDetector, refine: bool = True
) -> Optional[Detection]:
    corners, ids, _, _ = detector.detectBoard(gray)
    if ids is None or len(ids) < MIN_CORNERS:
        return None
    corners = corners.reshape(-1, 2).astype(np.float32)
    if refine:
        cv2.cornerSubPix(gray, corners.reshape(-1, 1, 2), (5, 5), (-1, -1), _SUBPIX)
    return Detection(corners, ids.reshape(-1).astype(np.int32), (gray.shape[1], gray.shape[0]))


def object_points(board: cv2.aruco.CharucoBoard, ids: np.ndarray) -> np.ndarray:
    return np.asarray(board.getChessboardCorners())[ids].reshape(-1, 3)


def render_png(spec: BoardSpec, width_px: int = 1200) -> bytes:
    """Render a crisp ChArUco board PNG with a half-square white margin."""
    px_per_sq = max(24, width_px // (spec.squares_x + 1))
    margin = px_per_sq // 2
    size = (
        spec.squares_x * px_per_sq + 2 * margin,
        spec.squares_y * px_per_sq + 2 * margin,
    )
    img = make_board(spec).generateImage(size, marginSize=margin, borderBits=1)
    ok, png = cv2.imencode(".png", img)
    if not ok:
        raise RuntimeError("Failed to encode ChArUco PNG.")
    return png.tobytes()


def set_key(path: Path, cam_name: str) -> str:
    return path.stem.removeprefix(cam_name + "_")


def read_gray(path: Path) -> Optional[np.ndarray]:
    img = cv2.imread(str(path), cv2.IMREAD_GRAYSCALE)
    return img


def load_dataset(
    path: str | Path,
    names: Dict[str, str],
    spec: BoardSpec,
    progress: Callable[[float, str], None] = lambda f, s: None,
) -> Observations:
    """Load and detect ChArUco corners in a dataset directory (`path/<cam_name>/*.png`)."""
    _, detector = make_detector(spec)
    root = Path(path)
    files = {s: sorted((root / n).glob("*.png")) for s, n in names.items()}
    total = max(sum(len(v) for v in files.values()), 1)
    done = 0
    obs: Observations = {}
    for socket, name in names.items():
        obs[socket] = {}
        for f in files[socket]:
            progress(
                done / total,
                f"Detecting {name} ({len(obs[socket]) + 1}/{len(files[socket])})",
            )
            done += 1
            gray = read_gray(f)
            det = None if gray is None else detect(gray, detector, refine=True)
            if det is not None:
                obs[socket][set_key(f, name)] = det
    return obs


if __name__ == "__main__":
    # Verify legacy-pattern detection against the shipped lossless target images.
    targets_dir = Path(__file__).resolve().parent.parent / "frontend" / "public" / "targets"
    for preset_id, (sx, sy, sq, _, _) in PRESET_BOARDS.items():
        spec = BoardSpec(sx, sy, sq, sq * MARKER_RATIO, "DICT_4X4_1000", legacy_pattern=True)
        assert spec.problem() is None, preset_id
        img_path = targets_dir / f"{preset_id}.webp"
        img = cv2.imread(str(img_path), cv2.IMREAD_GRAYSCALE)
        assert img is not None, f"Missing {img_path}"
        _, det_obj = make_detector(spec)
        det = detect(img, det_obj, refine=False)
        expected = (sx - 1) * (sy - 1)
        assert det is not None and len(det.ids) == expected, (
            f"{preset_id}: got {det and len(det.ids)} corners, expected {expected}"
        )
    for bad in (
        BoardSpec(11, 8, 3.0, 3.0),
        BoardSpec(11, 8, 3.0, 2.0, "DICT_INVALID"),
        BoardSpec(30, 30, 3.0, 2.0, "DICT_4X4_50"),
        BoardSpec(2, 8, 3.0, 2.0),
    ):
        assert bad.problem() is not None, bad
    png = render_png(BoardSpec(11, 8, 3.0, 2.25))
    decoded = cv2.imdecode(np.frombuffer(png, np.uint8), cv2.IMREAD_GRAYSCALE)
    _, det_obj = make_detector(BoardSpec(11, 8, 3.0, 2.25))
    det = detect(decoded, det_obj, refine=False)
    assert det is not None and len(det.ids) == 70
    print(f"charuco self-check ok ({len(PRESET_BOARDS)} presets verified)")
