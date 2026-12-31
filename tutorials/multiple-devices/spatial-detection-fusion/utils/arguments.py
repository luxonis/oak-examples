import argparse
from pathlib import Path

DEFAULT_CALIBRATION = Path(__file__).resolve().parents[1] / "calibration.json"


def initialize_argparser():
    """Initialize the argument parser for the script."""
    parser = argparse.ArgumentParser(
        description="Combine 3D detections from calibrated cameras in a bird's-eye view."
    )

    parser.add_argument(
        "-c",
        "--calibration",
        type=Path,
        default=DEFAULT_CALIBRATION,
        help="Calibration file. Defaults to calibration.json next to main.py.",
    )

    parser.add_argument(
        "-d",
        "--devices",
        nargs="+",
        default=[],
        help="Device IDs or IP addresses. Defaults to all calibrated devices.",
    )

    parser.add_argument(
        "--fps_limit",
        help="Frame rate limit in fps (default: %(default)s).",
        required=False,
        default=30,
        type=int,
    )

    args = parser.parse_args()

    return parser, args
