import argparse
import os
from pathlib import Path


def _default_output_dir() -> Path:
    storage = os.environ.get("OAKAGENT_STORAGE_APP")
    base = Path(storage) if storage else Path.cwd()
    return base / "camera_calibration_output"


def initialize_argparser():
    """Parse CLI arguments for the camera calibration app."""
    parser = argparse.ArgumentParser(
        description="Guided camera intrinsics & extrinsics calibration for OAK devices (RVC2 and RVC4)."
    )
    parser.add_argument(
        "-d",
        "--device",
        help="Optional name, DeviceID or IP of the camera to connect to.",
        default=None,
        type=str,
    )
    parser.add_argument(
        "--board-config",
        help="Local depthai-boards board JSON (e.g. boards/OAK-D-PRO.json). Overrides auto-detection.",
        default=None,
        type=Path,
    )
    parser.add_argument(
        "--boards-dir",
        help="Local depthai-boards checkout directory. By default fetched and cached from GitHub.",
        default=None,
        type=Path,
    )
    parser.add_argument(
        "--output-dir",
        help="Directory for saved datasets, calibration reports, and EEPROM backups.",
        default=_default_output_dir(),
        type=Path,
    )
    parser.add_argument(
        "--capture-fps",
        help="Live camera preview FPS (default: 15 on RVC2, 20 on RVC4).",
        default=None,
        type=float,
    )
    parser.add_argument(
        "--intrinsics-file",
        help="Optional DepthAI calibration JSON supplying fixed intrinsics for extrinsics-only mode.",
        default=None,
        type=Path,
    )
    parser.add_argument(
        "--replay-dataset",
        help="Replay an existing saved dataset directory instead of opening live camera streams.",
        default=None,
        type=Path,
    )
    parser.add_argument(
        "--dry-run",
        help="Do not write to device EEPROM on Flash (still writes backup and output JSON).",
        action="store_true",
    )
    parser.add_argument(
        "--no-frontend",
        help="Do not start the local HTTP server for frontend/dist.",
        action="store_true",
    )
    parser.add_argument(
        "--frontend-dir",
        help="Directory containing the built frontend index.html.",
        default=None,
        type=Path,
    )
    return parser, parser.parse_args()
