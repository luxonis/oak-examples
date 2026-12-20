import argparse


def initialize_argparser():
    """Initialize the argument parser for the script."""
    parser = argparse.ArgumentParser()

    parser.add_argument(
        "-m",
        "--model",
        help="HubAI detection model (default: %(default)s).",
        default="luxonis/yolov6-nano:r2-coco-512x288",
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
        help="Frame rate limit in fps. Defaults to 25.",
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
        "-a",
        "--axis",
        help="Use x for up and down or y for left and right (default: %(default)s).",
        required=False,
        default="x",
        choices=["x", "y"],
        type=str,
    )

    parser.add_argument(
        "-roi",
        "--roi_position",
        help="Line position from 0 to 1 (default: %(default)s).",
        required=False,
        default=0.5,
        type=float,
    )

    parser.add_argument(
        "--crossing_margin",
        help="Normalized half-width of the crossing band (default: %(default)s).",
        default=0.02,
        type=float,
    )

    parser.add_argument(
        "--track_labels",
        help="Model class IDs to count. By default, count every detected class.",
        nargs="+",
        type=int,
    )

    parser.add_argument(
        "--show_raw_detections",
        help="Show raw detector boxes in the Visualizer alongside tracked boxes.",
        action="store_true",
    )

    args = parser.parse_args()

    if args.track_labels is not None and any(label < 0 for label in args.track_labels):
        parser.error("--track_labels IDs must be non-negative")

    return parser, args
