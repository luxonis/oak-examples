import logging
import signal
import threading
from datetime import timedelta
from pathlib import Path

import depthai as dai

from utils.arguments import initialize_argparser
from utils.okvis_config import make_config
from utils.slam_node import OkvisSlam

logging.basicConfig(
    level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s"
)
logger = logging.getLogger(__name__)

HERE = Path(__file__).resolve().parent
BUNDLE_DIR = HERE / "okvis" / "bundle"
TEMPLATE = HERE / "okvis" / "okvis2_template.yaml"
CONFIG_PATH = Path("/tmp/okvis2_vislam.yaml")
SOCKETS = [dai.CameraBoardSocket.CAM_B, dai.CameraBoardSocket.CAM_C]
IMU_RATE_HZ = 200

_, args = initialize_argparser()
width, height = args.resolution

stop = threading.Event()
signal.signal(signal.SIGTERM, lambda *_: stop.set())

visualizer = dai.RemoteConnection(httpPort=8082)
device = dai.Device(dai.DeviceInfo(args.device)) if args.device else dai.Device()
if device.getPlatform() != dai.Platform.RVC4:
    raise RuntimeError(
        "This example runs okvis_live on the OAK 4 CPU and needs an RVC4 device."
    )
connected = {f.socket for f in device.getConnectedCameraFeatures()}
missing = [s.name for s in SOCKETS if s not in connected]
if missing:
    raise RuntimeError(
        f"This example needs the stereo pair on CAM_B and CAM_C; missing: {', '.join(missing)}"
    )

calibration = device.readCalibration()
config_text, _, imu_enabled = make_config(
    TEMPLATE.read_text(),
    calibration,
    SOCKETS,
    width,
    height,
    use_imu=not args.no_imu,
    loop_closure=args.loop_closure,
    overrides=dict(args.okvis),
)
CONFIG_PATH.write_text(config_text)
logger.info(
    "OKVIS2-X configuration from the device calibration (%s):\n%s",
    CONFIG_PATH,
    config_text.split("# additional camera parameters")[0],
)
logger.info(
    "IMU: %s",
    "on, camera-to-IMU transform from the device calibration" if imu_enabled else "off",
)

with dai.Pipeline(device) as pipeline:
    logger.info(
        "Creating pipeline: %s + %s at %dx%d, %g fps",
        *[s.name for s in SOCKETS],
        width,
        height,
        args.fps,
    )
    sync = pipeline.create(dai.node.Sync)
    sync.setSyncThreshold(timedelta(milliseconds=10))
    names = []
    for socket in SOCKETS:
        camera = pipeline.create(dai.node.Camera).build(socket, sensorFps=args.fps)
        output = camera.requestOutput(
            (width, height), dai.ImgFrame.Type.GRAY8, fps=args.fps
        )
        output.link(sync.inputs[socket.name])
        names.append(socket.name)

    imu_out = None
    if imu_enabled:
        imu = pipeline.create(dai.node.IMU)
        imu.enableIMUSensor(
            [dai.IMUSensor.ACCELEROMETER_RAW, dai.IMUSensor.GYROSCOPE_RAW], IMU_RATE_HZ
        )
        imu.setBatchReportThreshold(4)
        imu.setMaxBatchReports(20)
        imu_out = imu.out

    slam = pipeline.create(OkvisSlam).build(
        sync.out,
        imu_out,
        names,
        BUNDLE_DIR,
        CONFIG_PATH,
        imu_enabled,
        reset_after_lost=args.reset_after_lost,
    )

    visualizer.addTopic("Camera (CAM_B)", slam.image, "slam")
    visualizer.addTopic("Tracking status", slam.annotations, "slam")
    visualizer.addTopic("Trajectory", slam.trajectory, "map")
    visualizer.addTopic("Landmarks", slam.landmarks, "map")

    pipeline.start()
    logger.info("Pipeline started.")
    visualizer.registerPipeline(pipeline)

    while pipeline.isRunning() and not stop.is_set():
        if visualizer.waitKey(1) == ord("q"):
            logger.info("Got q key from the remote connection.")
            break
