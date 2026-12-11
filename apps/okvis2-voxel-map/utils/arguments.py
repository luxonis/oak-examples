import argparse
import os
import shlex
import sys


def initialize_argparser():
    """Initialize the argument parser for the script."""
    parser = argparse.ArgumentParser(
        formatter_class=argparse.ArgumentDefaultsHelpFormatter
    )
    parser.description = (
        "Builds a 3D voxel map from stereo depth placed by OKVIS2-X SLAM on the mono pair (CAM_B + CAM_C) "
        "and the IMU, and places people detected on the colour camera (CAM_A) in that map. Streams the "
        "camera view, detections and the map to the DepthAI Visualizer."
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
        help="Frame rate of the stereo pair, fed to the SLAM and the depth.",
        default=10,
        type=float,
    )
    parser.add_argument(
        "--slam-size",
        help="Resolution of the frames the SLAM tracks, as WIDTHxHEIGHT.",
        default="640x400",
        type=str,
    )
    parser.add_argument(
        "--imu",
        help=(
            "auto: use the IMU when the device calibration has the camera-to-IMU transform, else run the "
            "SLAM vision-only. assume-aligned: without that transform, take the IMU axes as the left camera's. "
            "off: vision-only."
        ),
        choices=["auto", "assume-aligned", "off"],
        default="auto",
    )
    parser.add_argument(
        "--depth",
        help=(
            "Depth source for the map and the detector: DepthAI NeuralDepth (small, medium or large model, "
            "each at its own input size) or the hardware StereoDepth at 640x400."
        ),
        choices=["neural-large", "neural-medium", "neural-small", "stereo"],
        default="neural-large",
    )
    parser.add_argument(
        "--depth-confidence",
        help="NeuralDepth confidence threshold (0-255); depth below it is dropped. DepthAI's default is 125.",
        default=156,
        type=int,
    )
    parser.add_argument(
        "--voxel-size", help="Voxel edge length in metres.", default=0.1, type=float
    )
    parser.add_argument(
        "--max-range",
        help="Depth beyond this distance in metres is not added to the map.",
        default=4.0,
        type=float,
    )
    parser.add_argument(
        "--cloud-fps",
        help="Depth frames per second added to the voxel map.",
        default=5.0,
        type=float,
    )
    parser.add_argument(
        "--classes",
        help="Comma-separated detector classes to place in the map.",
        default="person",
        type=str,
    )
    parser.add_argument(
        "--max-exposure-ms",
        help="Auto-exposure limit of the mono pair in milliseconds (short exposures keep features sharp when moving).",
        default=8.0,
        type=float,
    )
    parser.add_argument(
        "--slam-detection-threshold",
        help=(
            "OKVIS2-X keypoint detection threshold (uniformity radius in pixels). Default: 50 scaled to the SLAM "
            "image width (50 at 720 px, 44.4 at 640 px, as in the drone code), at least 18."
        ),
        default=None,
        type=float,
    )
    parser.add_argument(
        "--reset-after-lost",
        help=(
            "Restart the SLAM once tracking has been lost for this many seconds, or at once when its estimate "
            "diverges (implausible speed or position). The voxel map and the placed objects start over with it. "
            "0 disables the reset."
        ),
        default=3.0,
        type=float,
    )
    parser.add_argument(
        "--slam-max-memory",
        help=(
            "Restart the SLAM (and the map) when okvis_live uses more than this many MiB. OKVIS2-X keeps every "
            "keyframe, and with weak tracking nearly every frame becomes one. 0: no limit."
        ),
        default=1024,
        type=float,
    )
    parser.add_argument(
        "--save-ply",
        help=(
            "Write the occupied voxel centres to this PLY file when the app stops, and the map of each SLAM run "
            "before a reset to NAME.1.ply, NAME.2.ply, ..."
        ),
        default=None,
        type=str,
    )
    # Under oakctl the app gets no command line; APP_ARGS (oakctl app run --env APP_ARGS="...") stands in for it.
    argv = sys.argv[1:] or shlex.split(os.environ.get("APP_ARGS", ""))
    args = parser.parse_args(argv)
    return parser, args
