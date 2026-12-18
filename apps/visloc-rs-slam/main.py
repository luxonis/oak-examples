import logging
import os
import shutil
import signal
import tempfile
import threading
import time
from pathlib import Path

import depthai as dai
from depthai_nodes.runtime import serve_frontend

from utils.arguments import initialize_argparser
from utils.maps import MAPPING, NAME_RULE, MapStore, Mode, valid_name
from utils.slam_node import VislocSlam
from utils.visloc_backend import ensure_imu_extrinsics

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

_, args = initialize_argparser()

EXAMPLE_DIR = Path(__file__).resolve().parent
SIZE = (640, 400)
IMU_RATE_HZ = 200
TOPICS = ("Tracked image", "Tracked features", "Trajectories and landmarks")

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
store = MapStore(work_dir)

# The mode of the first run: --map/--localize (or VISLOC_MAP/VISLOC_LOCALIZE)
# when given, else the mode last chosen in the frontend, else mapping.
if args.localize:
    mode = Mode("localization", args.localize)
elif args.map:
    mode = Mode("mapping", args.map)
else:
    mode = store.load_mode() or MAPPING
    if mode != MAPPING:
        logger.info(f"Resuming the mode chosen in the frontend: {mode.describe()}.")


class Controller:
    """State shared between the frontend services and the run loop.

    A frontend switch sets ``next_mode`` and persists it; the run loop then
    stops the pipeline and the estimator and starts again in that mode with
    the same Visualizer connection.
    """

    def __init__(self, mode):
        self.lock = threading.Lock()
        self.mode = mode
        self.next_mode = None
        self.slam = None
        self.phase = "starting"
        self.notice = None
        self.stop = False
        self.pipeline_registered = False
        self.requested_at = None

    def switch(self, mode):
        with self.lock:
            if self.next_mode is not None or self.phase != "running":
                raise ValueError("The app is restarting; try again in a moment.")
            store.save_mode(mode)
            self.next_mode = mode
            self.phase = "restarting"
            self.requested_at = time.monotonic()
        logger.info(f"Frontend requested a restart into {mode.describe()}.")


controller = Controller(mode)


def reply(handler):
    """Frontend services answer {"ok": false, "message": ...} instead of raising.

    Not "error": the Visualizer treats a reply with an "error" key as a failed
    request, and the page would never see the reason.
    """

    def wrapped(request):
        try:
            return {
                "ok": True,
                **(handler(request if isinstance(request, dict) else {}) or {}),
            }
        except ValueError as error:
            return {"ok": False, "message": str(error)}
        except Exception as error:
            logger.exception("Frontend request failed")
            return {"ok": False, "message": f"Unexpected error: {error}"}

    return wrapped


@reply
def state_service(_request):
    with controller.lock:
        mode, slam, phase = controller.mode, controller.slam, controller.phase
        notice, pending = controller.notice, controller.next_mode
    live = slam.state() if slam is not None and phase == "running" else {}
    return {
        "mode": mode.kind,
        "map": mode.map,
        "phase": phase,
        "next": pending.to_json() if pending else None,
        "notice": notice,
        "live": live,
        "maps": store.list(),
    }


@reply
def save_service(request):
    name = str(request.get("name", "")).strip()
    if not valid_name(name):
        raise ValueError(NAME_RULE)
    with controller.lock:
        slam, phase, mode = controller.slam, controller.phase, controller.mode
    if slam is None or phase != "running":
        raise ValueError("The app is not running yet; try again in a moment.")
    if mode.kind != "mapping":
        raise ValueError("Maps are saved in mapping mode. Go back to mapping first.")
    if store.info(name) is not None and not request.get("replace"):
        return {"ok": False, "exists": True, "message": f"A map named {name!r} exists."}
    return {"id": slam.request_save(name, store.path(name))}


@reply
def load_service(request):
    name = str(request.get("name", ""))
    store.check_loadable(name)
    controller.switch(Mode("localization", name))
    return {}


@reply
def mapping_service(_request):
    controller.switch(MAPPING)
    return {}


@reply
def delete_service(request):
    name = str(request.get("name", ""))
    with controller.lock:
        mode = controller.mode
    if mode.kind == "localization" and mode.map == name:
        raise ValueError(
            f"The app is localizing in {name!r}; go back to mapping first."
        )
    store.delete(name)
    logger.info(f"Deleted the saved map {name!r}.")
    return {}


# `oakctl app stop` and the end of `oakctl app run` send SIGTERM. Python would
# exit at once; leave the run loop instead so the pipeline stops and the
# estimator saves the map.
def request_stop(signum, frame):
    controller.stop = True


signal.signal(signal.SIGTERM, request_stop)
signal.signal(signal.SIGINT, request_stop)


def run(mode, visualizer):
    """Run one mode until it stops, fails or the frontend asks for another.

    Returns the error that stopped it, or None.
    """
    started = time.monotonic()
    save_map = store.path(mode.map) if mode.kind == "mapping" and mode.map else None
    localize_map = None
    if mode.kind == "localization":
        store.check_loadable(mode.map)
        localize_map = store.path(mode.map)
    logger.info(f"Mode: {mode.describe()}.")

    device = dai.Device(dai.DeviceInfo(args.device)) if args.device else dai.Device()
    logger.info(f"Device: {device.getDeviceName()} ({device.getPlatform().name})")
    sockets = set(device.getConnectedCameras())
    missing = {dai.CameraBoardSocket.CAM_B, dai.CameraBoardSocket.CAM_C} - sockets
    if missing:
        raise SystemExit(
            "This example needs the CAM_B/CAM_C stereo pair; missing "
            f"{sorted(s.name for s in missing)}."
        )
    if not device.getConnectedIMU() or device.getConnectedIMU() == "NONE":
        raise SystemExit("This example needs a device with an IMU.")
    calibration = device.readCalibration()
    try:
        # Adds the nominal OAK 4 D / Pro IMU position when the unit has no IMU calibration.
        ensure_imu_extrinsics(calibration)
    except ValueError as error:
        raise SystemExit(str(error)) from None

    try:
        with dai.Pipeline(device) as pipeline:
            logger.info("Creating pipeline...")
            stereo_outputs = []
            for socket in (dai.CameraBoardSocket.CAM_B, dai.CameraBoardSocket.CAM_C):
                camera = pipeline.create(dai.node.Camera).build(
                    socket, sensorFps=args.fps
                )
                # Short exposures keep features sharp during motion.
                camera.initialControl.setAutoExposureLimit(args.max_exposure_us)
                stereo_outputs.append(
                    camera.requestOutput(
                        SIZE,
                        dai.ImgFrame.Type.GRAY8,
                        dai.ImgResizeMode.STRETCH,
                        args.fps,
                    )
                )

            imu = pipeline.create(dai.node.IMU)
            imu.enableIMUSensor(
                [dai.IMUSensor.ACCELEROMETER_RAW, dai.IMUSensor.GYROSCOPE_RAW],
                IMU_RATE_HZ,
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

            visualizer.addTopic(TOPICS[0], slam.image, "images")
            visualizer.addTopic(TOPICS[1], slam.annotations, "images")
            visualizer.addTopic(TOPICS[2], slam.map, "3d")

            logger.info("Pipeline created.")
            pipeline.start()
            logger.info("Pipeline started.")
            if controller.requested_at is not None:
                logger.info(
                    f"Restarted in {time.monotonic() - controller.requested_at:.1f} s "
                    "from the frontend request."
                )
                controller.requested_at = None
            else:
                logger.info(f"Started in {time.monotonic() - started:.1f} s.")
            if not controller.pipeline_registered:
                # The pipeline is the same in every mode; register it once so
                # restarts do not add the pipeline services again.
                visualizer.registerPipeline(pipeline)
                controller.pipeline_registered = True
            with controller.lock:
                controller.slam = slam
                controller.phase = "running"

            while pipeline.isRunning() and not controller.stop:
                with controller.lock:
                    if controller.next_mode is not None:
                        break
                key = visualizer.waitKey(1)
                if key == ord("q"):
                    logger.info("Got q key from the remote connection!")
                    controller.stop = True
            with controller.lock:
                controller.phase = "restarting"
            if controller.stop:
                logger.info("Stop requested; stopping the pipeline.")
            return slam.state()["failure"]
    finally:
        with controller.lock:
            controller.slam = None
        # Topics fed by host-created messages are removed explicitly so their
        # publisher threads stop before the pipeline and the connection go.
        for topic in TOPICS:
            try:
                visualizer.removeTopic(topic)
            except Exception:
                pass


with serve_frontend(
    args.frontend_dir or EXAMPLE_DIR / "frontend" / "dist",
    enabled=not args.no_frontend and not os.environ.get("OAKAPP_STATIC_FRONTEND_PORT"),
):
    visualizer = dai.RemoteConnection(serveFrontend=False)
    visualizer.registerService("Map State", state_service)
    visualizer.registerService("Save Map", save_service)
    visualizer.registerService("Load Map", load_service)
    visualizer.registerService("Start Mapping", mapping_service)
    visualizer.registerService("Delete Map", delete_service)

    while not controller.stop:
        mode = controller.mode
        try:
            failure = run(mode, visualizer)
        except ValueError as error:  # The saved map is missing or empty.
            failure = str(error)
        if controller.stop:
            break
        with controller.lock:
            requested, controller.next_mode = controller.next_mode, None
        if requested is not None:
            controller.notice = None
            controller.mode = requested
            logger.info(f"Restarting into {requested.describe()}.")
            continue
        if failure and mode.kind == "localization":
            # Never loop on a bad map: say why and fall back to a new map.
            controller.notice = (
                f"Could not localize in the map {mode.map!r}: {failure.rstrip('.')}. "
                "Switched back to mapping."
            )
            logger.error(controller.notice)
            store.save_mode(MAPPING)
            controller.mode = MAPPING
            continue
        if failure:
            raise SystemExit(f"SLAM stopped: {failure}")
        break
