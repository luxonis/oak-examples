import argparse


def initialize_argparser():
    """Initialize the argument parser for the script."""
    parser = argparse.ArgumentParser(
        formatter_class=argparse.ArgumentDefaultsHelpFormatter
    )

    subparsers = parser.add_subparsers(
        help="Mode of the script.", dest="mode", required=True
    )
    subparsers.add_parser("server", help="Run in server mode.")
    parser_client = subparsers.add_parser("client", help="Run in client mode.")
    parser_client.add_argument(
        "address", help="IP address of the host device.", type=str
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
        help="Video file to stream instead of live camera input.",
        required=False,
        default=None,
        type=str,
    )

    parser.add_argument(
        "-fps",
        "--fps_limit",
        help="FPS limit.",
        required=False,
        default=30,
        type=int,
    )

    args = parser.parse_args()

    return parser, args
