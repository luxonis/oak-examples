import argparse
import math


def positive_fps(value):
    try:
        fps = float(value)
    except ValueError as exc:
        raise argparse.ArgumentTypeError("FPS must be a positive number") from exc
    if not math.isfinite(fps) or fps <= 0:
        raise argparse.ArgumentTypeError("FPS must be a positive number")
    return fps


def initialize_argparser():
    """Initialize the argument parser for the script."""
    parser = argparse.ArgumentParser(
        formatter_class=argparse.ArgumentDefaultsHelpFormatter
    )
    parser.description = (
        "Check all connected camera sensors and IMU data in the DepthAI Visualizer, "
        "with YOLOv6 Nano detections, H.264 video, and depth on calibrated stereo devices."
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
        "--fps",
        type=positive_fps,
        default=30.0,
        help="Target frame rate for cameras, H.264 encoders, and stereo depth.",
    )

    args = parser.parse_args()

    return parser, args
