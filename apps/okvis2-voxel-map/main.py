#!/usr/bin/env python3
import logging
import re
import signal
import time
from pathlib import Path

import depthai as dai
import numpy as np

from utils.arguments import initialize_argparser
from utils.map_node import MapNode
from utils.mapper import Mapper
from utils.objects import ObjectMap
from utils.okvis_cfg import imu_pose, make_config
from utils.reset import SlamResetter
from utils.slam import OkvisRunner, rss_mib

logging.basicConfig(level=logging.INFO, format="%(message)s")
logger = logging.getLogger(__name__)

APP_DIR = Path(__file__).resolve().parent
NATIVE_BIN = APP_DIR / "native" / "bin"
OKVIS_CONFIG = Path("/tmp/okvis2_voxel_map.yaml")
LEFT, RIGHT, COLOR = (
    dai.CameraBoardSocket.CAM_B,
    dai.CameraBoardSocket.CAM_C,
    dai.CameraBoardSocket.CAM_A,
)
STEREO_SIZE = (640, 400)  # input of the hardware StereoDepth
NEURAL_MODELS = {
    "neural-small": dai.DeviceModelZoo.NEURAL_DEPTH_SMALL,
    "neural-medium": dai.DeviceModelZoo.NEURAL_DEPTH_MEDIUM,
    "neural-large": dai.DeviceModelZoo.NEURAL_DEPTH_LARGE,
}
STEREO_DISPARITY_ERROR_PX = (
    0.5  # used to stop free-space carving short of noisy far points
)

shutdown_requested = False


def _mib(value):
    return None if value is None else round(value)


def _handle_shutdown_signal(_signum, _frame):
    global shutdown_requested
    logger.info("Application received a stop signal. Stopping the app...")
    shutdown_requested = True


signal.signal(signal.SIGINT, _handle_shutdown_signal)
signal.signal(signal.SIGTERM, _handle_shutdown_signal)

_, args = initialize_argparser()
slam_w, slam_h = (int(v) for v in args.slam_size.lower().split("x"))

visualizer = dai.RemoteConnection(httpPort=8082)
device = dai.Device(dai.DeviceInfo(args.device)) if args.device else dai.Device()
if device.getPlatform() != dai.Platform.RVC4:
    raise RuntimeError("This example requires an OAK 4 (RVC4).")
sockets = {f.socket for f in device.getConnectedCameraFeatures()}
if not {LEFT, RIGHT, COLOR} <= sockets:
    raise RuntimeError(
        "This example needs CAM_A (colour) and the CAM_B + CAM_C stereo pair."
    )

calibration = device.readCalibration()
T_SC0, imu_source = imu_pose(calibration, LEFT, args.imu)
template = (NATIVE_BIN / "okvis2_template.yaml").read_text()
OKVIS_CONFIG.write_text(
    make_config(
        template,
        calibration,
        [LEFT, RIGHT],
        slam_w,
        slam_h,
        T_SC0,
        overrides=(
            {"detection_threshold": args.slam_detection_threshold}
            if args.slam_detection_threshold
            else None
        ),
    )
)
logger.info(
    f"SLAM: OKVIS2-X on CAM_B + CAM_C at {slam_w}x{slam_h}, IMU {imu_source}, detection threshold "
    + re.search(r"detection_threshold: (\S+)", OKVIS_CONFIG.read_text()).group(1)
)

# The OKVIS sensor frame S is the IMU when it is used, else the left camera (CAM_B).
T_S_B = np.eye(4) if T_SC0 is None else np.asarray(T_SC0, float)
T_B_A = np.array(calibration.getCameraExtrinsics(COLOR, LEFT), float)  # CAM_A in CAM_B
T_B_A[:3, 3] *= 0.01
# 'Up' in the world frame, for colouring by height: OKVIS with an IMU keeps z up (gravity aligned);
# vision-only the world frame is the first left camera frame (y down).
up = np.array([0.0, 0.0, 1.0]) if T_SC0 is not None else np.array([0.0, -1.0, 0.0])

baseline_m = abs(np.array(calibration.getCameraExtrinsics(LEFT, RIGHT))[0, 3] * 0.01)
DEPTH_SIZE = (
    tuple(dai.node.NeuralDepth.getInputSize(NEURAL_MODELS[args.depth]))
    if args.depth in NEURAL_MODELS
    else STEREO_SIZE
)
focal_px = np.array(calibration.getCameraIntrinsics(LEFT, *DEPTH_SIZE))[0, 0]
mapper = Mapper(
    size=args.voxel_size,
    max_range=args.max_range,
    depth_noise=STEREO_DISPARITY_ERROR_PX / (focal_px * baseline_m),
)
objects = ObjectMap(T_S_B @ T_B_A, max_range=2 * args.max_range)
slam = OkvisRunner(NATIVE_BIN / "okvis_live", OKVIS_CONFIG, None, T_SC0 is not None)
resetter = SlamResetter(
    slam,
    mapper,
    objects,
    args.reset_after_lost,
    save_ply=args.save_ply,
    max_rss_mib=args.slam_max_memory,
)
slam.on_pose = resetter.on_pose

with dai.Pipeline(device) as pipeline:
    logger.info("Creating pipeline...")
    platform = device.getPlatform()

    left_cam = pipeline.create(dai.node.Camera).build(LEFT, sensorFps=args.fps)
    right_cam = pipeline.create(dai.node.Camera).build(RIGHT, sensorFps=args.fps)
    color_cam = pipeline.create(dai.node.Camera).build(COLOR)
    for cam in (left_cam, right_cam):
        cam.initialControl.setAutoExposureLimit(int(args.max_exposure_ms * 1000))

    depth_left = left_cam.requestOutput(
        DEPTH_SIZE, dai.ImgFrame.Type.GRAY8, fps=args.fps
    )
    depth_right = right_cam.requestOutput(
        DEPTH_SIZE, dai.ImgFrame.Type.GRAY8, fps=args.fps
    )
    if args.depth in NEURAL_MODELS:
        # NeuralDepth rectifies the pair itself, from the device calibration.
        stereo = pipeline.create(dai.node.NeuralDepth).build(
            depth_left, depth_right, NEURAL_MODELS[args.depth]
        )
        stereo.initialConfig.setConfidenceThreshold(args.depth_confidence)
    else:
        stereo = pipeline.create(dai.node.StereoDepth).build(
            depth_left,
            depth_right,
            presetMode=dai.node.StereoDepth.PresetMode.DEFAULT,
        )
    logger.info(f"Depth: {args.depth} at {DEPTH_SIZE[0]}x{DEPTH_SIZE[1]}")

    model_description = dai.NNModelDescription.fromYamlFile(
        f"yolov6_nano_r2_coco.{platform.name}.yaml"
    )
    nn_archive = dai.NNArchive(dai.getModelFromZoo(model_description))
    detector = pipeline.create(dai.node.SpatialDetectionNetwork).build(
        color_cam, stereo, nn_archive, fps=10
    )
    detector.setBoundingBoxScaleFactor(
        0.3
    )  # depth from the centre of the box, not the background
    detector.setDepthLowerThreshold(300)
    detector.setDepthUpperThreshold(int(2 * args.max_range * 1000))
    class_names = nn_archive.getConfig().model.heads[0].metadata.classes
    wanted = {c.strip() for c in args.classes.split(",") if c.strip()}
    labels = {i: name for i, name in enumerate(class_names) if name in wanted}
    if not labels:
        raise RuntimeError(f"none of {sorted(wanted)} is a class of the detector")

    imu = pipeline.create(dai.node.IMU)
    imu.enableIMUSensor(
        [dai.IMUSensor.ACCELEROMETER_CALIBRATED, dai.IMUSensor.GYROSCOPE_CALIBRATED],
        200,
    )
    imu.setBatchReportThreshold(4)
    imu.setMaxBatchReports(20)

    map_node = pipeline.create(MapNode).build(
        left=left_cam.requestOutput(
            (slam_w, slam_h), dai.ImgFrame.Type.GRAY8, fps=args.fps
        ),
        right=right_cam.requestOutput(
            (slam_w, slam_h), dai.ImgFrame.Type.GRAY8, fps=args.fps
        ),
        imu=imu.out,
        depth=stereo.depth,
        detections=detector.out,
        slam=slam,
        resetter=resetter,
        mapper=mapper,
        objects=objects,
        labels=labels,
        class_names=list(class_names),
        up=up,
        T_S_B=T_S_B,
        cloud_fps=args.cloud_fps,
        cloud_stride=2,
        map_fps=1.0,
    )

    visualizer.addTopic("Camera", detector.passthrough, "camera")
    visualizer.addTopic("Detections", detector.out, "camera")
    visualizer.addTopic("Status", map_node.status_out, "camera")
    visualizer.addTopic("Voxel map", map_node.map_out, "map")

    resetter.start()
    mapper.start()
    logger.info("Pipeline created.")
    pipeline.start()
    logger.info("Pipeline started.")
    visualizer.registerPipeline(pipeline)

    last_log = 0.0
    try:
        while pipeline.isRunning():
            if shutdown_requested:
                break
            resetter.check()
            key = visualizer.waitKey(1)
            if key == ord("q"):
                logger.info("Got q key from the remote connection!")
                break
            if key == ord("c"):
                mapper.map.reset()
                logger.info("Voxel map cleared.")
            if key == ord("r"):
                resetter.reset("requested with the r key")
            now = time.monotonic()
            if now - last_log >= 10:
                last_log = now
                st, ob, rates = mapper.state(), objects.state(), map_node.rates()
                logger.info(
                    f"Rates [1/s]: stereo pairs {rates['frame_sets']} depth {rates['depth']} "
                    f"detector {rates['detection_msgs']} | SLAM frames {slam.received} accepted {slam.accepted} poses {slam.poses} "
                    f"keyframes {slam.keyframes} resets {resetter.resets} reinit_s {resetter.reinit_s[-5:]} "
                    f"rss_mib okvis {_mib(rss_mib(slam.pid()))} python {_mib(rss_mib())} "
                    f"quality {slam.quality} position {np.round(mapper.position(), 3).tolist()} | clouds in map {st['n']['clouds']} "
                    f"({st['cloud_fps']}/s, no pose {st['n']['no_pose']}, lost {st['n']['lost']}) "
                    f"| voxels {st['voxels']} occupied {st['occupied']} "
                    f"| detections {ob['detections']} placed {ob['placed']} objects {ob['objects']} "
                    f"| detector classes seen {dict(map_node.seen.most_common(5))}"
                )
    finally:
        pipeline.stop()
        mapper.stop()
        slam.stop()
        if args.save_ply:
            Path(args.save_ply).write_bytes(mapper.map.ply())
            logger.info(f"Voxel map saved to {args.save_ply}")
