import logging
from pathlib import Path

import depthai as dai
from depthai_nodes.node import (
    FrameCropper,
    GatherData,
    ParsingNeuralNetwork,
    Tiling,
)
from utils.arguments import initialize_argparser
from utils.merge_img_detections import MergeImgDetections
from utils.host_qr_scanner import QRScanner

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

_, args = initialize_argparser()

IMG_SIZES = {"2160p": (3840, 2160), "1080p": (1920, 1080), "720p": (1280, 720)}
IMG_SHAPE = IMG_SIZES[args.input_size]
OVERLAP = 0.2
GRID_MATRIX = None
GLOBAL_DETECTION = False

visualizer = dai.RemoteConnection(httpPort=8082)
device = dai.Device(dai.DeviceInfo(args.device)) if args.device else dai.Device()

with dai.Pipeline(device) as pipeline:
    logger.info("Creating pipeline...")

    platform = device.getPlatform()
    frame_type = (
        dai.ImgFrame.Type.BGR888i
        if platform == dai.Platform.RVC4
        else dai.ImgFrame.Type.BGR888p
    )
    model_description = dai.NNModelDescription.fromYamlFile(
        f"qrdet_nano.{platform.name}.yaml"
    )
    nn_archive = dai.NNArchive(dai.getModelFromZoo(model_description))

    if args.media_path:
        replay = pipeline.create(dai.node.ReplayVideo)
        replay.setReplayVideoFile(Path(args.media_path))
        replay.setOutFrameType(frame_type)
        replay.setLoop(True)
        replay.setFps(args.fps_limit)
        replay.setSize(IMG_SHAPE)
        cam_out = replay.out
    else:
        cam = pipeline.create(dai.node.Camera).build()
        cam_out = cam.requestOutput(IMG_SHAPE, type=frame_type, fps=args.fps_limit)

    grid_size = (args.columns, args.rows)

    tile_manager = pipeline.create(Tiling).build(
        canvasShape=IMG_SHAPE,
        overlap=OVERLAP,
        gridSize=grid_size,
        gridMatrix=GRID_MATRIX,
        globalDetection=GLOBAL_DETECTION,
        resizeShape=nn_archive.getInputSize(),
        resizeMode=dai.ImageManipConfig.ResizeMode.STRETCH,
    )

    tiling_cropper = (
        pipeline.create(FrameCropper)
        .fromManipConfigs(
            inputManipConfigs=tile_manager.out,
            maxOutputFrameSize=nn_archive.getInputWidth()
            * nn_archive.getInputHeight()
            * 3,
            waitForConfig=False,
        )
        .build(
            inputImage=cam_out,
        )
    )

    nn = pipeline.create(ParsingNeuralNetwork).build(
        input=tiling_cropper.out, nnSource=nn_archive
    )

    gathered_detections = pipeline.create(GatherData).build(
        inputData=nn.out,
        inputReference=cam_out,
        cameraFps=args.fps_limit,
        waitCountFn=lambda _: tile_manager.tileCount,
    )

    merged_detections = pipeline.create(MergeImgDetections).build(
        input=gathered_detections.out
    )

    filtered_detections = pipeline.create(dai.node.ImgDetectionsFilter)
    filtered_detections.setRunOnHost(True)
    nms = filtered_detections.initialConfig
    nms.minConfidence = 0.3
    nms.overlapMode = dai.ImgDetectionsFilterConfig.OverlapMode.NMS
    nms.overlapIouThreshold = 0.2
    nms.suppressWithinInputs = True
    nms.sortByConfidence = True
    merged_detections.out.link(filtered_detections.inputs["tiles"])

    scanner = pipeline.create(QRScanner).build(
        preview=cam_out,
        nn=filtered_detections.out,
        tile_positions=tile_manager.tilePositions,
    )
    scanner.inputs["detections"].setBlocking(False)
    scanner.inputs["detections"].setMaxSize(2)
    scanner.inputs["preview"].setBlocking(False)
    scanner.inputs["preview"].setMaxSize(2)

    visualizer.addTopic("Video", cam_out, "images")
    visualizer.addTopic("Visualizations", scanner.out, "images")
    visualizer.addTopic("Tiling grid", scanner.out_grid, "images")

    logger.info("Pipeline created.")
    pipeline.start()
    logger.info("Pipeline started.")
    visualizer.registerPipeline(pipeline)

    while pipeline.isRunning():
        pipeline.processTasks()
        key = visualizer.waitKey(1)
        if key == ord("q"):
            logger.info("Got q key from the remote connection!")
            break
