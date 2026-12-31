import argparse

import depthai as dai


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
        "-fps",
        "--fps_limit",
        help="FPS limit for the model runtime.",
        required=False,
        default=None,
        type=int,
    )

    parser.add_argument(
        "--no-frontend", action="store_true", help="Use a separate frontend server."
    )
    parser.add_argument(
        "--frontend-dir", help="Directory containing the built frontend index.html."
    )

    parser.add_argument(
        "--depth-backend",
        type=str.upper,
        choices=dai.node.Depth.Algorithm.__members__,
        default="AUTO",
        help="Depth algorithm. Availability depends on the device.",
    )
    parser.add_argument(
        "--depth-model",
        type=str.upper,
        choices=[
            name
            for name in dai.DeviceModelZoo.__members__
            if name.startswith("NEURAL_DEPTH_")
        ],
        help="Pin a device model for the NEURAL backend.",
    )
    args = parser.parse_args()
    if args.depth_model and args.depth_backend != "NEURAL":
        parser.error("--depth-model requires --depth-backend NEURAL")

    return parser, args
