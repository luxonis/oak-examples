import argparse
import os
from pathlib import Path


def initialize_argparser():
    """Initialize the argument parser for the script."""
    parser = argparse.ArgumentParser(
        formatter_class=argparse.ArgumentDefaultsHelpFormatter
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
        "--no-frontend", action="store_true", help="Use a separate frontend server."
    )
    parser.add_argument(
        "--frontend-dir",
        type=Path,
        help="Directory containing the built frontend index.html.",
    )
    parser.add_argument(
        "--storage",
        type=Path,
        default=Path(
            os.environ.get(
                "OAKAGENT_STORAGE_APP", Path(__file__).resolve().parents[3] / "data"
            )
        ),
        help="Directory for the history of replaced calibrations.",
    )
    return parser, parser.parse_args()
