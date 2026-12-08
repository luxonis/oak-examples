import logging
import os
import shutil
import signal
import tempfile
from pathlib import Path

import depthai as dai

from utils.arguments import initialize_argparser
from utils.visloc_backend import ensure_imu_extrinsics
from utils.slam_node import VislocSlam

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

_, args = initialize_argparser()

EXAMPLE_DIR = Path(__file__).resolve().parent
SIZE = (640, 400)
IMU_RATE_HZ = 200

binary = (
    Path(args.binary) if args.binary else EXAMPLE_DIR / "native" / "bin" / "visloc_slam"
)
if not binary.is_file():
    raise SystemExit(
        f"visloc-rs estimator not found at {binary}. Build it with `bash native/build.sh` "
        "or pass --binary."
    )
if not os.access(binary, os.X_OK):
    # The OAK 4 app package does not keep the executable bit of files under /app.
    runnable = Path(tempfile.mkdtemp(prefix="visloc-rs-slam-")) / binary.name
    shutil.copy2(binary, runnable)
    runnable.chmod(0o755)
    binary = runnable
work_dir = (
    Path(args.work_dir or os.environ.get("OAKAGENT_STORAGE_APP", "/tmp"))
    / "visloc-rs-slam"
)
save_map = work_dir / "maps" / args.map if args.map else None
localize_map = work_dir / "maps" / args.localize if args.localize else None
if localize_map is not None and not (localize_map / "map.json").is_file():
    saved = sorted(p.parent.name for p in (work_dir / "maps").glob("*/map.json"))
    raise SystemExit(
        f"No saved map named {args.localize!r} in {work_dir / 'maps'}. "
        f"Saved maps: {', '.join(saved) or 'none'}. Make one with --map {args.localize}."
    )

if localize_map is not None:
    logger.info(f"Mode: localization against the saved map {localize_map}.")
elif save_map is not None:
    logger.info(f"Mode: SLAM; the map is saved to {save_map} on a clean stop.")
else:
    logger.info("Mode: SLAM with a temporary map.")

visualizer = dai.RemoteConnection(httpPort=8082)
device = dai.Device(dai.DeviceInfo(args.device)) if args.device else dai.Device()
logger.info(f"Device: {device.getDeviceName()} ({device.getPlatform().name})")

sockets = set(device.getConnectedCameras())
missing = {dai.CameraBoardSocket.CAM_B, dai.CameraBoardSocket.CAM_C} - sockets
if missing:
    raise SystemExit(
        f"This example needs the CAM_B/CAM_C stereo pair; missing {sorted(s.name for s in missing)}."
    )
if not device.getConnectedIMU() or device.getConnectedIMU() == "NONE":
    raise SystemExit("This example needs a device with an IMU.")

calibration = device.readCalibration()
try:
    # Adds the nominal OAK 4 D / Pro IMU position when the unit has no IMU calibration.
    ensure_imu_extrinsics(calibration)
except ValueError as error:
    raise SystemExit(str(error)) from None

# `oakctl app stop` and the end of `oakctl app run` send SIGTERM. Python would
# exit at once; leave the main loop instead so the pipeline stops and the
# estimator saves the map.
stop_requested = False


def request_stop(signum, frame):
    global stop_requested
    stop_requested = True


signal.signal(signal.SIGTERM, request_stop)

topics = ("Tracked image", "Tracked features", "Trajectories and landmarks")
try:
    with dai.Pipeline(device) as pipeline:
        logger.info("Creating pipeline...")
        stereo_outputs = []
        for socket in (dai.CameraBoardSocket.CAM_B, dai.CameraBoardSocket.CAM_C):
            camera = pipeline.create(dai.node.Camera).build(socket, sensorFps=args.fps)
            # Short exposures keep features sharp during motion.
            camera.initialControl.setAutoExposureLimit(args.max_exposure_us)
            stereo_outputs.append(
                camera.requestOutput(
                    SIZE, dai.ImgFrame.Type.GRAY8, dai.ImgResizeMode.STRETCH, args.fps
                )
            )

        imu = pipeline.create(dai.node.IMU)
        imu.enableIMUSensor(
            [dai.IMUSensor.ACCELEROMETER_RAW, dai.IMUSensor.GYROSCOPE_RAW], IMU_RATE_HZ
        )
        imu.setBatchReportThreshold(10)
        imu.setMaxBatchReports(20)

        slam = pipeline.create(VislocSlam).build(
            left=stereo_outputs[0],
            right=stereo_outputs[1],
            imu=imu.out,
            calibration=calibration,
            binary=binary,
            config=EXAMPLE_DIR / "native" / "visloc_config.json",
            work_dir=work_dir,
            frontend=args.frontend,
            max_map_mb=args.max_map_mb,
            save_map=save_map,
            localize_map=localize_map,
        )

        visualizer.addTopic(topics[0], slam.image, "images")
        visualizer.addTopic(topics[1], slam.annotations, "images")
        visualizer.addTopic(topics[2], slam.map, "3d")

        logger.info("Pipeline created.")
        pipeline.start()
        logger.info("Pipeline started.")
        visualizer.registerPipeline(pipeline)

        while pipeline.isRunning() and not stop_requested:
            key = visualizer.waitKey(1)
            if key == ord("q"):
                logger.info("Got q key from the remote connection!")
                break
        if stop_requested:
            logger.info("Stop requested; stopping the pipeline.")
finally:
    # Topics fed by host-created messages are removed explicitly so their
    # publisher threads stop before the connection is destroyed.
    for topic in topics:
        try:
            visualizer.removeTopic(topic)
        except Exception:
            pass
