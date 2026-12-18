import logging
import signal
from threading import Event
from pathlib import Path

import depthai as dai
from utils.oak_arguments import initialize_argparser
from utils.scripts import get_client_script, get_server_script

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

_, args = initialize_argparser()

device = dai.Device(dai.DeviceInfo(args.device)) if args.device else dai.Device()

with dai.Pipeline(device) as pipeline:
    logger.info("Creating pipeline...")
    platform = pipeline.getDefaultDevice().getPlatformAsString()

    camera_control = None
    if args.media_path:
        replay = pipeline.create(dai.node.ReplayVideo)
        replay.setReplayVideoFile(Path(args.media_path))
        replay.setOutFrameType(dai.ImgFrame.Type.NV12)
        replay.setLoop(True)
        replay.setFps(args.fps_limit)
        replay.setSize(1920, 1440)
        cam_out = replay.out
    else:
        cam = pipeline.create(dai.node.Camera).build(dai.CameraBoardSocket.CAM_A)
        sensor = next(
            feature
            for feature in device.getConnectedCameraFeatures()
            if feature.socket == dai.CameraBoardSocket.CAM_A
        )
        size = min(1920, sensor.width), min(1440, sensor.height)
        cam_out = cam.requestOutput(
            size, type=dai.ImgFrame.Type.NV12, fps=args.fps_limit
        )
        camera_control = cam.inputControl

    video_enc = pipeline.create(dai.node.VideoEncoder).build(
        cam_out,
        frameRate=args.fps_limit,
        profile=dai.VideoEncoderProperties.Profile.MJPEG,
    )

    script = pipeline.create(dai.node.Script)
    if platform == "RVC2":
        script.setProcessor(dai.ProcessorType.LEON_CSS)

    video_enc.bitstream.link(script.inputs["frame"])
    script.inputs["frame"].setBlocking(False)
    script.inputs["frame"].setMaxSize(1)

    if args.mode == "client":
        script.setScript(get_client_script(args.address))
    else:
        script.setScript(get_server_script())

    if camera_control is not None:
        script.outputs["control"].link(camera_control)

    logger.info("Pipeline created.")
    stop_requested = Event()
    signal.signal(signal.SIGINT, lambda *_: stop_requested.set())
    signal.signal(signal.SIGTERM, lambda *_: stop_requested.set())
    pipeline.start()
    logger.info("Pipeline started.")
    while pipeline.isRunning() and not stop_requested.is_set():
        # A live server can have no host tasks. Periodically check stop signals.
        pipeline.processTasks(waitForTasks=True, timeoutSeconds=0.1)
