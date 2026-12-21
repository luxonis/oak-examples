import argparse
import os
from pathlib import Path

import depthai as dai


def initialize_argparser():
    """Initialize the argument parser for the script."""
    parser = argparse.ArgumentParser(
        formatter_class=argparse.ArgumentDefaultsHelpFormatter
    )
    parser.description = (
        "Guided IMU calibration: six static poses for the accelerometer and gyroscope, then a recording of an "
        "AprilGrid for the IMU -> camera rotation, translation and time shift. Flashes them after confirmation."
    )
    parser.add_argument(
        "-d",
        "--device",
        help="Optional name, DeviceID or IP of the camera to connect to.",
        required=False,
        default=None,
        type=str,
    )
    parser.add_argument(
        "--board-config",
        help="Local depthai-boards board JSON (e.g. boards/OAK-D-PRO.json). By default it is looked up on GitHub.",
        default=None,
        type=Path,
    )
    parser.add_argument(
        "--camera",
        help="Camera that records the target, e.g. CAM_B. The IMU extrinsics are stored against it. "
        "By default the left or right camera when it has fixed focus, else the camera the board design names.",
        default=None,
        type=lambda name: dai.CameraBoardSocket.__members__[name.upper()],
    )
    parser.add_argument(
        "--capture-seconds",
        help="Capture duration per pose.",
        default=4.0,
        type=float,
    )
    parser.add_argument(
        "--output-dir",
        help="Directory for calibration reports and EEPROM backups.",
        # OAKAGENT_STORAGE_APP is the persistent app storage when running standalone on RVC4.
        default=Path(os.environ.get("OAKAGENT_STORAGE_APP", "."))
        / "imu_calibration_output",
        type=Path,
    )
    parser.add_argument(
        "--no-frontend", action="store_true", help="Use a separate frontend server."
    )
    parser.add_argument(
        "--frontend-dir", help="Directory containing the built frontend index.html."
    )
    args = parser.parse_args()
    if args.capture_seconds < 1.0:
        parser.error("--capture-seconds must be at least 1")
    return parser, args
