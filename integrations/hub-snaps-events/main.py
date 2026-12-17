import logging

import os
from pathlib import Path
from dotenv import load_dotenv

import depthai as dai
from depthai_nodes.node import ParsingNeuralNetwork
from depthai_nodes.node import SnapsUploader

from utils.snaps_producer import SnapsProducer
from utils.arguments import initialize_argparser

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

load_dotenv(override=True)

_, args = initialize_argparser()

if args.fps_limit and args.media_path:
    args.fps_limit = None
    logger.info(
        "WARNING: FPS limit is set but media path is provided. FPS limit will be ignored."
    )

if args.api_key:
    os.environ["DEPTHAI_HUB_API_KEY"] = args.api_key

visualizer = dai.RemoteConnection(httpPort=8082)
device = dai.Device(dai.DeviceInfo(args.device)) if args.device else dai.Device()

with dai.Pipeline(device) as pipeline:
    logger.info("Creating pipeline...")

    platform = device.getPlatform()
    model_description = dai.NNModelDescription.fromYamlFile(
        f"yolov6_nano_r2_coco.{platform.name}.yaml"
    )
    nn_archive = dai.NNArchive(dai.getModelFromZoo(model_description))
    all_classes = nn_archive.getConfigV1().model.heads[0].metadata.classes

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
        replay.setSize(nn_archive.getInputWidth(), nn_archive.getInputHeight())

    input_node = replay if args.media_path else pipeline.create(dai.node.Camera).build()

    nn_with_parser = pipeline.create(ParsingNeuralNetwork).build(
        input_node, nn_archive, fps=args.fps_limit
    )

    # filter and rename detection labels
    labels_to_keep = []
    label_map = {}
    for curr_class in args.class_names:
        try:
            curr_index = all_classes.index(curr_class)
            labels_to_keep.append(curr_index)
            label_map[curr_index] = curr_class
        except ValueError:
            logger.warning(
                f"Class `{curr_class}` not predicted by the model, skipping."
            )

    det_process_filter = pipeline.create(dai.node.ImgDetectionsFilter)
    det_process_filter.initialConfig.labelsToKeep = labels_to_keep
    det_process_filter.initialConfig.minConfidence = args.confidence_threshold
    det_process_filter.initialConfig.maxConfidence = float("inf")
    nn_with_parser.out.link(det_process_filter.inputs["detections"])

    snaps_producer = pipeline.create(SnapsProducer).build(
        frame=nn_with_parser.passthrough,
        detections=det_process_filter.out,
        time_interval=args.time_interval,
    )
    snaps_uploader = pipeline.create(SnapsUploader).build(snaps_producer.out)

    visualizer.addTopic("Video", nn_with_parser.passthrough, "images")
    visualizer.addTopic("Visualizations", det_process_filter.out, "images")

    logger.info("Pipeline created.")

    pipeline.start()
    logger.info("Pipeline started.")
    visualizer.registerPipeline(pipeline)

    while pipeline.isRunning():
        key = visualizer.waitKey(1)
        if key == ord("q"):
            logger.info("Got q key from the remote connection!")
            break
