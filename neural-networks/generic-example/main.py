import logging

import os
from dotenv import load_dotenv

import depthai as dai
from depthai_nodes.node import ParsingNeuralNetwork, ImgFrameOverlay, ApplyColormap

from utils.arguments import initialize_argparser
from utils.input import create_input_node

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

load_dotenv(override=True)

_, args = initialize_argparser()

if args.api_key:
    os.environ["DEPTHAI_HUB_API_KEY"] = args.api_key

visualizer = dai.RemoteConnection(httpPort=8082)
device = dai.Device(dai.DeviceInfo(args.device)) if args.device else dai.Device()
platform = device.getPlatformAsString()
logger.info(f"Platform: {platform}")

with dai.Pipeline(device) as pipeline:
    logger.info("Creating pipeline...")

    # model
    default_description = dai.NNModelDescription(f"yolov6_nano_r2_coco.{platform}.yaml")

    if args.model.endswith(".tar.xz"):
        nn_archive = dai.NNArchive(args.model)
    else:
        model_description = (
            default_description
            if default_description.model == args.model
            else dai.NNModelDescription(args.model, platform=platform)
        )
        nn_archive = dai.NNArchive(dai.getModelFromZoo(model_description))

    # media/camera input
    input_node = create_input_node(
        pipeline,
        platform,
        args.media_path,
    )

    nn_with_parser = pipeline.create(ParsingNeuralNetwork).build(
        input_node, nn_archive, fps=args.fps_limit
    )

    # annotation and visualization
    if args.overlay_mode:
        # transform output array to colormap
        apply_colormap_node = pipeline.create(ApplyColormap).build(nn_with_parser.out)
        # overlay frames
        overlay_frames_node = pipeline.create(ImgFrameOverlay).build(
            nn_with_parser.passthrough,
            apply_colormap_node.out,
        )
        visualizer.addTopic("Video", overlay_frames_node.out, "images")
    else:
        visualizer.addTopic("Video", nn_with_parser.passthrough, "images")
    visualizer.addTopic("Detections", nn_with_parser.out, "images")

    logger.info("Pipeline created.")
    pipeline.start()
    logger.info("Pipeline started.")
    visualizer.registerPipeline(pipeline)

    while pipeline.isRunning():
        key = visualizer.waitKey(1)
        if key == ord("q"):
            logger.info("Got q key from the remote connection!")
            break
