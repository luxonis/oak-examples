import logging

import depthai as dai
from depthai_nodes.node import ApplyDepthColormap, ParsingNeuralNetwork
from utils.annotation_node import AnnotationNode

from utils.arguments import initialize_argparser

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

CAMERA_RESOLUTION = (640, 400)
BENCHMARK_REPORT_INTERVAL_SECONDS = 1

_, args = initialize_argparser()

visualizer = dai.RemoteConnection(httpPort=8082)
device = dai.Device(dai.DeviceInfo(args.device)) if args.device else dai.Device()
platform = device.getPlatform().name
frame_type = (
    dai.ImgFrame.Type.BGR888p if platform == "RVC2" else dai.ImgFrame.Type.BGR888i
)
logger.info(f"Platform: {platform}")

if not args.fps_limit:
    args.fps_limit = 10 if platform == "RVC2" else 25
    logger.info(
        f"\nFPS limit set to {args.fps_limit} for {platform} platform. If you want to set a custom FPS limit, use the --fps_limit flag.\n"
    )

if len(device.getConnectedCameras()) < 3:
    raise ValueError(
        "Device must have 3 cameras (color, left and right) in order to run this example."
    )

with dai.Pipeline(device) as pipeline:
    logger.info("Creating pipeline...")
    pipeline.enablePipelineDebugging(True)

    # depth estimation model
    model_description = dai.NNModelDescription.fromYamlFile(
        f"deeplab_v3_plus.{platform}.yaml"
    )
    nn_archive = dai.NNArchive(dai.getModelFromZoo(model_description))

    # camera input
    color = pipeline.create(dai.node.Camera).build(dai.CameraBoardSocket.CAM_A)
    color_output = color.requestOutput(
        size=CAMERA_RESOLUTION,
        type=dai.ImgFrame.Type.NV12,
        fps=args.fps_limit,
        enableUndistortion=True,
    )

    depth = pipeline.create(dai.node.Depth)
    depth.build(
        dai.node.Depth.Algorithm.AUTO, fps=args.fps_limit, size=CAMERA_RESOLUTION
    )
    depth.setAlignTo(color_output)

    depth_colored = pipeline.create(ApplyDepthColormap).build(
        frame=depth.depth,
    )

    manip = pipeline.create(dai.node.ImageManip)
    manip.initialConfig.setOutputSize(*nn_archive.getInputSize())
    manip.initialConfig.setFrameType(frame_type)
    manip.setMaxOutputFrameSize(
        nn_archive.getInputSize()[0] * nn_archive.getInputSize()[1] * 3
    )
    color_output.link(manip.inputImage)

    nn = pipeline.create(ParsingNeuralNetwork).build(
        nnSource=nn_archive, input=manip.out
    )
    nn.getParser(dai.node.SegmentationParser).setBackgroundClass(False)

    # annotation
    annotation_node = pipeline.create(AnnotationNode).build(
        preview=color_output,
        depth=depth_colored.out,
        mask=nn.out,
    )

    output_segmentation_encoder = pipeline.create(dai.node.VideoEncoder).build(
        input=annotation_node.output_segmentation,
        frameRate=args.fps_limit,
        profile=dai.VideoEncoderProperties.Profile.H264_MAIN,
    )

    output_cutout_encoder = pipeline.create(dai.node.VideoEncoder).build(
        input=annotation_node.output_cutout,
        frameRate=args.fps_limit,
        profile=dai.VideoEncoderProperties.Profile.H264_MAIN,
    )

    output_depth_encoder = pipeline.create(dai.node.VideoEncoder).build(
        input=annotation_node.output_depth,
        frameRate=args.fps_limit,
        profile=dai.VideoEncoderProperties.Profile.H264_MAIN,
    )

    # visualization
    visualizer.addTopic("Segmentation", output_segmentation_encoder.out)
    visualizer.addTopic("Cutout", output_cutout_encoder.out)
    visualizer.addTopic("Depth", output_depth_encoder.out)

    logger.info("Pipeline created.")
    pipeline.start()
    logger.info("Pipeline started.")
    visualizer.registerPipeline(pipeline)

    while pipeline.isRunning():
        key = visualizer.waitKey(1)
        if key == ord("q"):
            logger.info("Got q key. Exiting...")
            break
