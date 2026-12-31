import argparse


def initialize_argparser():
    """Initialize the argument parser for the script."""
    parser = argparse.ArgumentParser()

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
        help="Frame rate limit in fps. Defaults to 10 on RVC2 and 30 on RVC4.",
        required=False,
        default=None,
        type=int,
    )

    parser.add_argument(
        "-media",
        "--media_path",
        help="Video file to replay instead of live camera input.",
        required=False,
        default=None,
        type=str,
    )

    parser.add_argument(
        "-t",
        "--threshold",
        default=0.25,
        type=float,
        help="Minimum movement as a fraction of frame width or height (default: %(default)s).",
    )

    args = parser.parse_args()

    return parser, args
