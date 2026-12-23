import argparse


def resolution(value: str):
    try:
        width, height = (int(v) for v in value.lower().split("x"))
    except ValueError:
        raise argparse.ArgumentTypeError(
            "use WIDTHxHEIGHT, for example 640x400"
        ) from None
    return width, height


def override(value: str):
    key, sep, val = value.partition("=")
    if not sep or not key.strip():
        raise argparse.ArgumentTypeError("use KEY=VALUE")
    return key.strip(), val.strip()


def initialize_argparser():
    """Initialize the argument parser for the script."""
    parser = argparse.ArgumentParser()
    parser.formatter_class = argparse.ArgumentDefaultsHelpFormatter
    parser.description = "OKVIS2-X visual-inertial SLAM on the CAM_B + CAM_C stereo pair and the IMU of an OAK 4."

    parser.add_argument(
        "-d",
        "--device",
        help="Optional name, DeviceID or IP of the camera to connect to.",
        default=None,
        type=str,
    )
    parser.add_argument(
        "-fps", "--fps", help="Camera frame rate.", default=15.0, type=float
    )
    parser.add_argument(
        "-r",
        "--resolution",
        help="Image size fed to OKVIS2-X, WIDTHxHEIGHT.",
        default="640x400",
        type=resolution,
    )
    parser.add_argument(
        "--no-imu", help="Run vision-only, without the IMU.", action="store_true"
    )
    parser.add_argument(
        "--loop-closure",
        help="Enable OKVIS2-X loop closure (experimental: diverged on a static OAK 4 Pro in testing).",
        action="store_true",
    )
    parser.add_argument(
        "--reset-after-lost",
        help="Restart OKVIS2-X with a new map once tracking has been lost or the estimate has diverged for this "
        "many seconds. 0 disables.",
        default=3.0,
        type=float,
        metavar="SECONDS",
    )
    parser.add_argument(
        "--okvis",
        help="Override a single-line OKVIS2-X setting of okvis/okvis2_template.yaml, e.g. --okvis max_num_keypoints=400. "
        "Repeat for more.",
        action="append",
        default=[],
        type=override,
        metavar="KEY=VALUE",
    )
    return parser, parser.parse_args()
