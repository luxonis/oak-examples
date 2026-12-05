import argparse


def initialize_argparser():
    """Initialize the argument parser for the script."""
    parser = argparse.ArgumentParser(
        formatter_class=argparse.ArgumentDefaultsHelpFormatter
    )
    parser.description = (
        "Visual-inertial odometry with visloc-rs on the CAM_B/CAM_C stereo pair and IMU "
        "of an OAK 4 device. Streams the tracked image, tracked features, the trajectory "
        "and sparse landmarks to the DepthAI Visualizer."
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
        "--fps",
        help="Stereo camera frame rate.",
        required=False,
        default=20,
        type=int,
    )
    parser.add_argument(
        "--max-exposure-us",
        help="Auto-exposure limit in microseconds; shorter limits reduce motion blur.",
        required=False,
        default=5000,
        type=int,
    )
    parser.add_argument(
        "--frontend",
        help="visloc-rs frontend: 'stereo' matches features between CAM_B and CAM_C; "
        "'independent' tracks each camera separately.",
        choices=["stereo", "independent"],
        default="stereo",
    )
    parser.add_argument(
        "--max-map-mb",
        help="Stop when the on-disk sparse map exceeds this size in MB.",
        required=False,
        default=2048,
        type=int,
    )
    parser.add_argument(
        "--binary",
        help="Path to the visloc-rs estimator built by native/build.sh "
        "(default: native/bin/visloc_vio).",
        required=False,
        default=None,
        type=str,
    )
    parser.add_argument(
        "--work-dir",
        help="Directory for the estimator's calibration, log and sparse map "
        "(default: $OAKAGENT_STORAGE_APP or /tmp).",
        required=False,
        default=None,
        type=str,
    )

    args = parser.parse_args()
    if not 5 <= args.fps <= 30:
        parser.error("--fps must be between 5 and 30.")
    if not 100 <= args.max_exposure_us <= 20000:
        parser.error("--max-exposure-us must be between 100 and 20000.")

    return parser, args
