import logging
import os
import shutil
import tempfile
from pathlib import Path

import depthai as dai

from utils.arguments import initialize_argparser
from utils.visloc_backend import ensure_imu_extrinsics
from utils.vio_node import VislocVio

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

_, args = initialize_argparser()

EXAMPLE_DIR = Path(__file__).resolve().parent
SIZE = (640, 400)
IMU_RATE_HZ = 200

binary = (
    Path(args.binary) if args.binary else EXAMPLE_DIR / "native" / "bin" / "visloc_vio"
)
if not binary.is_file():
    raise SystemExit(
        f"visloc-rs estimator not found at {binary}. Build it with `bash native/build.sh` "
        "or pass --binary."
    )
if not os.access(binary, os.X_OK):
    # The OAK 4 app package does not keep the executable bit of files under /app.
    runnable = Path(tempfile.mkdtemp(prefix="visloc-rs-vio-")) / binary.name
    shutil.copy2(binary, runnable)
    runnable.chmod(0o755)
    binary = runnable
work_dir = (
    Path(args.work_dir or os.environ.get("OAKAGENT_STORAGE_APP", "/tmp"))
    / "visloc-rs-vio"
)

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

topics = ("Tracked image", "Tracked features", "Trajectory and landmarks")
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

        vio = pipeline.create(VislocVio).build(
            left=stereo_outputs[0],
            right=stereo_outputs[1],
            imu=imu.out,
            calibration=calibration,
            binary=binary,
            config=EXAMPLE_DIR / "native" / "visloc_config.json",
            work_dir=work_dir,
            frontend=args.frontend,
            max_map_mb=args.max_map_mb,
        )

        visualizer.addTopic(topics[0], vio.image, "images")
        visualizer.addTopic(topics[1], vio.annotations, "images")
        visualizer.addTopic(topics[2], vio.map, "3d")

        logger.info("Pipeline created.")
        pipeline.start()
        logger.info("Pipeline started.")
        visualizer.registerPipeline(pipeline)

        while pipeline.isRunning():
            key = visualizer.waitKey(1)
            if key == ord("q"):
                logger.info("Got q key from the remote connection!")
                break
finally:
    # Topics fed by host-created messages are removed explicitly so their
    # publisher threads stop before the connection is destroyed.
    for topic in topics:
        try:
            visualizer.removeTopic(topic)
        except Exception:
            pass
