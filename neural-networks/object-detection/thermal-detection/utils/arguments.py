import argparse


def initialize_argparser():
    """Initialize the argument parser for the script."""
    parser = argparse.ArgumentParser()

    parser.add_argument(
        "-m",
        "--model",
        help="HubAI model (default: %(default)s).",
        default="luxonis/thermal-person-detection:256x192",
        type=str,
    )

    parser.add_argument(
        "-d",
        "--device",
        help="Camera name, device ID or IP address.",
        required=False,
        default=None,
        type=str,
    )

    parser.add_argument(
        "-fps",
        "--fps_limit",
        help="Camera or replay frame rate limit. Defaults to 20 fps.",
        required=False,
        default=None,
        type=int,
    )

    parser.add_argument(
        "-media",
        "--media_path",
        help="Thermal video to replay instead of live input from an OAK Thermal.",
        required=False,
        default=None,
        type=str,
    )

    args = parser.parse_args()

    return parser, args
