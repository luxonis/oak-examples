"""Board config loading, auto-detection, preparation, and validation from luxonis/depthai-boards."""

import copy
import io
import json
import re
import tarfile
import urllib.request
from pathlib import Path
from typing import Dict, List, Optional, Sequence

import depthai as dai

BOARDS_ARCHIVE_URL = "https://codeload.github.com/luxonis/depthai-boards/tar.gz/main"
_BATCH = re.compile(r"batch/[^/]+\.json")
_WANTED = re.compile(r"boards/[^/]+\.json|batch/[^/]+\.json|batch/eeprom/[^/]+\.json")
DEFAULT_HFOV = 70.0
DEFAULT_LENS_POSITION = 135
SUPPORTED_SENSOR_TYPES = (dai.CameraSensorType.COLOR, dai.CameraSensorType.MONO)


def _fetch_archive() -> bytes:
    with urllib.request.urlopen(BOARDS_ARCHIVE_URL, timeout=10) as response:
        return response.read()


def _read_archive(data: bytes) -> Dict[str, dict]:
    archive = tarfile.open(fileobj=io.BytesIO(data))
    files = {}
    for m in archive.getmembers():
        path = m.name.split("/", 1)[-1]
        if m.isfile() and _WANTED.fullmatch(path):
            f = archive.extractfile(m)
            if f is not None:
                files[path] = json.load(f)
    return files


def _read_dir(root: Path) -> Dict[str, dict]:
    return {
        p.relative_to(root).as_posix(): json.loads(p.read_text())
        for p in root.glob("**/*.json")
        if _WANTED.fullmatch(p.relative_to(root).as_posix())
    }


class Boards:
    """depthai-boards configs keyed by file name (e.g. 'OAK-D-PRO.json')."""

    def __init__(self, files: Dict[str, dict]):
        self._files = files
        self.names = sorted(
            p[len("boards/") :] for p in files if p.startswith("boards/")
        )

    def get(self, name: str) -> dict:
        return copy.deepcopy(self._files[f"boards/{name}"]["board_config"])

    def detect(self, eeprom: dai.EepromData, device_name: str) -> Optional[str]:
        """Find matching board JSON via batch EEPROM match or normalized product name."""
        for path, batch in self._files.items():
            if not _BATCH.fullmatch(path):
                continue
            for variant in batch.get("variants", []):
                entry = self._files.get(f"batch/{variant.get('eeprom')}")
                config = variant.get("board_config_file")
                if (
                    config in self.names
                    and entry
                    and (entry.get("productName"), entry.get("boardName"))
                    == (eeprom.productName, eeprom.boardName)
                ):
                    return config
        for raw in (device_name, eeprom.productName, eeprom.boardName):
            if not raw:
                continue
            tokens = raw.replace(" ", "-").upper().split("-")
            name = (
                "-".join(t for t in tokens if t not in ("AF", "FF", "9782")) + ".json"
            )
            if name in self.names:
                return name
        return None


def load_boards(boards_dir: Optional[Path], cache_dir: Path) -> Boards:
    """Load from local directory, else GitHub archive (cached), else cache, else empty."""
    if boards_dir is not None:
        return Boards(_read_dir(boards_dir))
    cache = cache_dir / "depthai_boards.tar.gz"
    try:
        data = _fetch_archive()
        cache_dir.mkdir(parents=True, exist_ok=True)
        cache.write_bytes(data)
    except OSError:
        data = cache.read_bytes() if cache.exists() else b""
    try:
        return Boards(_read_archive(data)) if data else Boards({})
    except tarfile.TarError:
        return Boards({})


def board_from_device(
    features: Sequence[dai.CameraFeatures], calibration: dai.CalibrationHandler
) -> dict:
    """Synthesize a board config from connected color/mono cameras and stored EEPROM."""
    eeprom = calibration.getEepromData()
    supported = [
        f
        for f in features
        if f.supportedTypes and f.supportedTypes[0] in SUPPORTED_SENSOR_TYPES
    ]
    sockets = {f.socket.name for f in supported}
    cameras: Dict[str, dict] = {}
    roots: List[str] = []
    stored_roots = set()
    for f in sorted(supported, key=lambda x: x.socket.name):
        s = f.socket.name
        kind = "color" if f.supportedTypes[0] == dai.CameraSensorType.COLOR else "mono"
        cam_data = eeprom.cameraData.get(f.socket)
        name = {
            "CAM_A": "rgb",
            "CAM_B": "left",
            "CAM_C": "right",
        }.get(s, s.lower())
        entry: dict = {
            "name": name,
            "type": kind,
            "hfov": float(getattr(cam_data, "hfovDeg", 0) or DEFAULT_HFOV),
        }
        extrinsics = cam_data.extrinsics if cam_data is not None else None
        target = extrinsics.toCameraSocket if extrinsics is not None else dai.CameraBoardSocket.AUTO
        if target.name in sockets and target.name != s:
            st = extrinsics.specTranslation
            entry["extrinsics"] = {
                "to_cam": target.name,
                "specTranslation": {"x": float(st.x), "y": float(st.y), "z": float(st.z)},
                "rotation": {"r": 0.0, "p": 0.0, "y": 0.0},
            }
        else:
            roots.append(s)
            if extrinsics is not None and target == dai.CameraBoardSocket.AUTO:
                stored_roots.add(s)
        cameras[s] = entry

    # Join separate components through their roots, ending at an EEPROM root when available.
    roots.sort(key=lambda s: s in stored_roots)
    for src, dst in zip(roots, roots[1:]):
        cameras[src]["extrinsics"] = {
            "to_cam": dst,
            "specTranslation": {"x": 0.0, "y": 0.0, "z": 0.0},
            "rotation": {"r": 0.0, "p": 0.0, "y": 0.0},
        }

    board: dict = {
        "name": eeprom.boardName or eeprom.productName or "Connected device",
        "revision": eeprom.boardRev or "",
        "cameras": cameras,
    }
    if "CAM_B" in cameras and "CAM_C" in cameras:
        board["stereo_config"] = {"left_cam": "CAM_B", "right_cam": "CAM_C"}
    return board


def prepare(
    board: dict,
    features: Sequence[dai.CameraFeatures],
    stored_intrinsics: Optional[Dict[str, dict]] = None,
) -> dict:
    """Attach live hardware metadata and stored intrinsics info to a board config."""
    out = copy.deepcopy(board)
    feat_map = {
        f.socket.name: f
        for f in features
        if f.supportedTypes and f.supportedTypes[0] in SUPPORTED_SENSOR_TYPES
    }
    stored = stored_intrinsics or {}
    cameras = {}
    for s, cam in out.get("cameras", {}).items():
        if cam.get("type") not in ("color", "mono"):
            continue
        f = feat_map.get(s)
        connected = f is not None
        st = stored.get(s)
        default_lens = (
            st["lensPosition"]
            if st and st.get("lensPosition") is not None and 0 <= st["lensPosition"] <= 255
            else DEFAULT_LENS_POSITION
        )
        hfov = float(cam.get("hfov") or DEFAULT_HFOV)
        model = cam.get("model") or ("fisheye" if hfov >= 115.0 else "perspective")
        cameras[s] = {
            **cam,
            "hfov": hfov,
            "model": model,
            "enabled": bool(cam.get("enabled", connected)) and connected,
            "connected": connected,
            "sensorName": f.sensorName if f else "",
            "size": [int(f.width), int(f.height)] if f else [0, 0],
            "hasAutofocus": bool(f.hasAutofocus) if f else False,
            "lensPosition": int(cam.get("lensPosition", default_lens)),
            "storedIntrinsics": st
            or {"available": False, "source": None, "width": 0, "height": 0, "model": None, "lensPosition": None},
        }
    out["cameras"] = cameras
    # Keep stereo_config only if both cameras exist.
    stereo = out.get("stereo_config")
    if stereo and (stereo.get("left_cam") not in cameras or stereo.get("right_cam") not in cameras):
        out.pop("stereo_config", None)
    return out


def problems(board: dict, extrinsics_only: bool = False) -> List[str]:
    """Validate an edited board config before capture."""
    errs: List[str] = []
    cams = board.get("cameras", {})
    enabled = {s: c for s, c in cams.items() if c.get("enabled")}
    if not enabled:
        return ["Enable at least one connected camera."]

    names: List[str] = []
    for s, c in enabled.items():
        if not c.get("connected", True):
            errs.append(f"{s} is enabled but not connected.")
        name = str(c.get("name", "")).strip()
        if not name:
            errs.append(f"{s} needs a camera name.")
        elif name in names:
            errs.append(f"Duplicate camera name '{name}'.")
        names.append(name)
        if float(c.get("hfov", 0)) <= 0:
            errs.append(f"{name or s}: HFOV must be positive.")
        if c.get("hasAutofocus"):
            lp = int(c.get("lensPosition", -1))
            if not (0 <= lp <= 255):
                errs.append(f"{name or s}: lens position must be between 0 and 255.")
        if extrinsics_only and not c.get("storedIntrinsics", {}).get("available"):
            errs.append(
                f"{name or s} ({s}): no stored intrinsics available for extrinsics-only mode."
            )

    if len(enabled) > 1:
        # Build undirected adjacency of extrinsics edges among enabled cameras.
        adj: Dict[str, List[str]] = {s: [] for s in enabled}
        edges = 0
        for s, c in enabled.items():
            to_cam = c.get("extrinsics", {}).get("to_cam")
            if to_cam in enabled and to_cam != s:
                adj[s].append(to_cam)
                adj[to_cam].append(s)
                edges += 1
        start = next(iter(enabled))
        seen = {start}
        stack = [start]
        while stack:
            cur = stack.pop()
            for nxt in adj[cur]:
                if nxt not in seen:
                    seen.add(nxt)
                    stack.append(nxt)
        if len(seen) < len(enabled):
            missing = ", ".join(sorted(set(enabled) - seen))
            errs.append(f"Extrinsics chain is disconnected ({missing} not linked).")
        elif edges >= len(enabled):
            errs.append("Extrinsics links contain a cycle; set one camera as root without 'to camera'.")
    return errs
