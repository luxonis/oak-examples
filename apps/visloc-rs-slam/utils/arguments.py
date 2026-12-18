import argparse
import os
import re


def initialize_argparser():
    """Initialize the argument parser for the script."""
    parser = argparse.ArgumentParser(
        formatter_class=argparse.ArgumentDefaultsHelpFormatter
    )
    parser.description = (
        "Visual-inertial SLAM with visloc-rs on the CAM_B/CAM_C stereo pair and IMU "
        "of an OAK 4 device: odometry, a sparse map that can be saved, and localization "
        "against a saved map. Streams the tracked image, tracked features, the VIO and "
        "map-frame trajectories and sparse landmarks to the DepthAI Visualizer."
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
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument(
        "--map",
        help="Also save the map under this name in the app storage when the app "
        "stops cleanly, replacing an older map of that name. Maps can be saved at any "
        "time from the frontend too. Standalone: set VISLOC_MAP=NAME with oakctl --env.",
        metavar="NAME",
        default=os.environ.get("VISLOC_MAP") or None,
        type=str,
    )
    mode.add_argument(
        "--localize",
        help="Load the map saved under this name and correct the odometry into its "
        "frame with map fixes. No new map is built. Without --map or --localize the "
        "app starts in the mode last chosen in the frontend. Standalone: set "
        "VISLOC_LOCALIZE=NAME with oakctl --env.",
        metavar="NAME",
        default=os.environ.get("VISLOC_LOCALIZE") or None,
        type=str,
    )
    parser.add_argument(
        "--max-map-mb",
        help="Stop when the estimator, which holds the whole map in memory, "
        "exceeds this size in MB.",
        required=False,
        default=2048,
        type=int,
    )
    parser.add_argument(
        "--binary",
        help="Path to the visloc-rs estimator built by native/build.sh "
        "(default: native/bin/visloc_slam).",
        required=False,
        default=None,
        type=str,
    )
    parser.add_argument(
        "--work-dir",
        help="Directory for the estimator's calibration, log and maps "
        "(default: $OAKAGENT_STORAGE_APP or /tmp, plus visloc-rs-slam).",
        required=False,
        default=None,
        type=str,
    )
    parser.add_argument(
        "--no-frontend", action="store_true", help="Use a separate frontend server."
    )
    parser.add_argument(
        "--frontend-dir", help="Directory containing the built frontend index.html."
    )

    args = parser.parse_args()
    if not 5 <= args.fps <= 30:
        parser.error("--fps must be between 5 and 30.")
    if not 100 <= args.max_exposure_us <= 20000:
        parser.error("--max-exposure-us must be between 100 and 20000.")
    if args.map and args.localize:
        parser.error(
            "--map (VISLOC_MAP) and --localize (VISLOC_LOCALIZE) exclude each other."
        )
    for name in (args.map, args.localize):
        if name is not None and not re.fullmatch(
            r"[A-Za-z0-9][A-Za-z0-9_-]{0,63}", name
        ):
            parser.error(
                "Map names use letters, digits, '_' and '-' (at most 64 characters)."
            )

    return parser, args
