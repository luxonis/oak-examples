import argparse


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
        "-media",
        "--media_path",
        help="Path to the media files you aim to run the model on. If not set, the model will run on the camera input.",
        required=False,
        default=None,
        type=str,
    )

    parser.add_argument(
        "-a",
        "--axis",
        help="Axis for cumulative counting.",
        required=False,
        default="y",
        choices=["x", "y"],
        type=str,
    )

    parser.add_argument(
        "-pos",
        "--axis_position",
        help="Position of the axis. Default is 0.5 - axis placed in the middle of the frame.",
        required=False,
        default=0.5,
        type=float,
    )

    parser.add_argument(
        "--disparity_threshold",
        help="Keep normalized disparity above this value (0–254, replay 40, live 125).",
        default=argparse.SUPPRESS,
        type=int,
    )
    args = parser.parse_args()
    if not hasattr(args, "disparity_threshold"):
        args.disparity_threshold = 40 if args.media_path else 125
    if not 0 <= args.disparity_threshold < 255:
        parser.error("--disparity_threshold must be between 0 and 254")

    return parser, args
