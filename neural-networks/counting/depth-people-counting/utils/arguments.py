import argparse


def initialize_argparser():
    """Initialize the argument parser for the script."""
    parser = argparse.ArgumentParser(
        formatter_class=argparse.ArgumentDefaultsHelpFormatter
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
        "-media",
        "--media_path",
        help="Stereo recording folder containing left.mp4, right.mp4 and calib.json.",
        required=False,
        default=None,
        type=str,
    )

    parser.add_argument(
        "-a",
        "--axis",
        help="Use x for up and down or y for left and right.",
        required=False,
        default="y",
        choices=["x", "y"],
        type=str,
    )

    parser.add_argument(
        "-pos",
        "--axis_position",
        help="Line position from 0 to 1, with 0.5 at the center.",
        required=False,
        default=0.5,
        type=float,
    )

    parser.add_argument(
        "--disparity_threshold",
        help="Disparity cutoff from 0 to 254. Defaults to 40 for replay and 125 for live input.",
        default=argparse.SUPPRESS,
        type=int,
    )
    args = parser.parse_args()
    if not hasattr(args, "disparity_threshold"):
        args.disparity_threshold = 40 if args.media_path else 125
    if not 0 <= args.disparity_threshold < 255:
        parser.error("--disparity_threshold must be between 0 and 254")

    return parser, args
