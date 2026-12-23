import logging
from pathlib import Path

import depthai as dai
from depthai_nodes.node import ParsingNeuralNetwork

from utils.arguments import initialize_argparser
from utils.blur_detections import BlurBackground

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

_, args = initialize_argparser()

visualizer = dai.RemoteConnection(httpPort=8082)
device = dai.Device(dai.DeviceInfo(args.device)) if args.device else dai.Device()
platform = device.getPlatform().name
logger.info(f"Platform: {platform}")

frame_type = (
    dai.ImgFrame.Type.BGR888i if platform == "RVC4" else dai.ImgFrame.Type.BGR888p
)

if args.fps_limit is None:
    args.fps_limit = 15 if platform == "RVC2" else 30
    logger.info(
        f"\nFPS limit set to {args.fps_limit} for {platform} platform. If you want to set a custom FPS limit, use the --fps_limit flag.\n"
    )

with dai.Pipeline(device) as pipeline:
    logger.info("Creating pipeline...")

    # person segmentation model
    seg_model_description = dai.NNModelDescription.fromYamlFile(
        f"deeplab_v3_plus.{platform}.yaml"
    )

    # media/camera input
    if args.media_path:
        replay = pipeline.create(dai.node.ReplayVideo)
        replay.setReplayVideoFile(Path(args.media_path))
        replay.setOutFrameType(frame_type)
        replay.setLoop(True)
    else:
        cam = pipeline.create(dai.node.Camera).build()
    input_node = replay if args.media_path else cam

    seg_nn: ParsingNeuralNetwork = pipeline.create(ParsingNeuralNetwork).build(
        input_node, seg_model_description, fps=args.fps_limit
    )
    seg_nn.getParser(dai.node.SegmentationParser).setBackgroundClass(False)

    blur_background = pipeline.create(BlurBackground).build(
        seg_nn.passthrough, seg_nn.out
    )

    visualizer.addTopic("Background blur", blur_background.out)

    logger.info("Pipeline created.")
    pipeline.start()
    logger.info("Pipeline started.")
    visualizer.registerPipeline(pipeline)

    while pipeline.isRunning():
        key = visualizer.waitKey(1)
        if key == ord("q"):
            logger.info("Got q key. Exiting...")
            break
