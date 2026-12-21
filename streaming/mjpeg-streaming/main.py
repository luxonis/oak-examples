import logging
import time
from pathlib import Path

import depthai as dai
from depthai_nodes.node import ParsingNeuralNetwork
from utils.arguments import initialize_argparser
from utils.mjpeg_streamer import MJPEGStreamer

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

_, args = initialize_argparser()


device = dai.Device(dai.DeviceInfo(args.device)) if args.device else dai.Device()


with dai.Pipeline(device) as pipeline:
    logger.info("Creating pipeline...")

    platform = device.getPlatform()
    model_description = dai.NNModelDescription.fromYamlFile(
        f"yolov6_nano_r2_coco.{platform.name}.yaml"
    )
    nn_archive = dai.NNArchive(dai.getModelFromZoo(model_description))

    if args.media_path:
        replay = pipeline.create(dai.node.ReplayVideo)
        replay.setReplayVideoFile(Path(args.media_path))
        replay.setOutFrameType(
            dai.ImgFrame.Type.BGR888i
            if platform == dai.Platform.RVC4
            else dai.ImgFrame.Type.BGR888p
        )
        replay.setLoop(True)
        if args.fps_limit:
            replay.setFps(args.fps_limit)
            args.fps_limit = None  # only want to set it once
        width, height = nn_archive.getInputWidth(), nn_archive.getInputHeight()
        if width is None or height is None:
            raise ValueError("Replay requires a model with a fixed input size.")
        replay.setSize(width, height)
        input_node = replay.out
    else:
        input_node = pipeline.create(dai.node.Camera).build()

    nn_with_parser = pipeline.create(ParsingNeuralNetwork).build(
        input_node, nn_archive, fps=args.fps_limit
    )

    heads = nn_archive.getConfigV1().model.heads
    mjpeg_streamer = pipeline.create(MJPEGStreamer).build(
        preview=nn_with_parser.passthrough,
        nn=nn_with_parser.out,
        labels=(heads[0].metadata.classes or []) if heads else [],
    )

    logger.info("Pipeline created.")
    try:
        pipeline.start()
        logger.info("Pipeline started.")

        while pipeline.isRunning():
            pipeline.processTasks(waitForTasks=True)
            time.sleep(0.001)
    finally:
        mjpeg_streamer.server.shutdown()
        mjpeg_streamer.server.server_close()
