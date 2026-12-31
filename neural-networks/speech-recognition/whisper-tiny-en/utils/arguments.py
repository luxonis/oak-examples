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
        "-a",
        "--audio_file",
        type=str,
        required=False,
        default=None,
        help="Audio file to transcribe once at startup.",
    )

    parser.add_argument(
        "--file_only",
        action="store_true",
        help="Disable microphone recording. Requires --audio_file.",
    )
    args = parser.parse_args()
    if args.file_only and not args.audio_file:
        parser.error("--file_only requires --audio_file")

    return parser, args
