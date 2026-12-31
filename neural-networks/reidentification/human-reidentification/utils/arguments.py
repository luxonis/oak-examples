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
        help="Frame rate limit in fps. Defaults to 2 on RVC2 and 10 on RVC4.",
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
        "-id",
        "--identify",
        help="Match people by body or face (default: %(default)s).",
        required=False,
        default="pose",
        choices=["pose", "face"],
        type=str,
    )

    parser.add_argument(
        "-cos",
        "--cos_similarity_threshold",
        help="Minimum cosine similarity. Defaults to 0.8 for pose and 0.1 for face.",
        required=False,
        default=None,
        type=float,
    )

    args = parser.parse_args()

    return parser, args
