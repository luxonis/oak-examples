import logging
from pathlib import Path
from datetime import timedelta

import depthai as dai
from depthai_nodes.node import ParsingNeuralNetwork
from utils.box_processing_node import BoxProcessingNode
from utils.arguments import initialize_argparser

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)


_, args = initialize_argparser()
EXAMPLE_DIR = Path(__file__).resolve().parent
MODEL_DIR = EXAMPLE_DIR / "depthai_models"

IMG_WIDTH, IMG_HEIGHT = 640, 400
CAMERA_RESOLUTION = (IMG_WIDTH, IMG_HEIGHT)

visualizer = dai.RemoteConnection(httpPort=8082)
device = dai.Device(args.device) if args.device else dai.Device()
if device.getIrDrivers() and not device.setIrLaserDotProjectorIntensity(1.0):
    logger.warning("Failed to enable IR laser dot projector.")

with dai.Pipeline(device) as p:
    platform = device.getPlatform()

    model_description = dai.NNModelDescription.fromYamlFile(
        str(MODEL_DIR / f"box_instance_segmentation.{platform.name}.yaml")
    )
    nn_archive = dai.NNArchive(
        dai.getModelFromZoo(
            model_description,
        )
    )

    color = p.create(dai.node.Camera).build(dai.CameraBoardSocket.CAM_A)
    color_output = color.requestOutput(
        CAMERA_RESOLUTION,
        dai.ImgFrame.Type.RGB888i,
        fps=args.fps_limit,
        enableUndistortion=True,
    )

    depth = p.create(dai.node.Depth)
    config = (
        {"config": dai.DeviceModelZoo.__members__[args.depth_model]}
        if args.depth_model
        else {}
    )
    depth.build(
        dai.node.Depth.Algorithm.__members__[args.depth_backend],
        fps=args.fps_limit,
        size=CAMERA_RESOLUTION,
        **config,
    )
    depth.setAlignTo(color_output)

    pcl = p.create(dai.node.PointCloud)
    pcl.initialConfig.setOrganized(True)
    pcl.initialConfig.setLengthUnit(dai.LengthUnit.CENTIMETER)
    pcl.initialConfig.setTargetCoordinateSystem(dai.CameraBoardSocket.CAM_A)
    depth.depth.link(pcl.inputDepth)
    logger.info(
        "Depth: %s (%s)", depth.getResolvedAlgorithm(), depth.getResolvedConfig()
    )
    color_output.link(pcl.inputColor)

    manip = p.create(dai.node.ImageManip)
    manip.initialConfig.setOutputSize(*nn_archive.getInputSize())
    manip.initialConfig.setFrameType(
        dai.ImgFrame.Type.BGR888p
        if platform == dai.Platform.RVC2
        else dai.ImgFrame.Type.BGR888i
    )
    manip.setMaxOutputFrameSize(
        nn_archive.getInputSize()[0] * nn_archive.getInputSize()[1] * 3
    )

    color_output.link(manip.inputImage)

    nn = p.create(ParsingNeuralNetwork).build(nnSource=nn_archive, input=manip.out)

    if platform == dai.Platform.RVC2:
        nn.setNNArchive(nn_archive, numShaves=7)

    nn.getParser(dai.node.DetectionParser).setConfidenceThreshold(0.7)
    nn.getParser(dai.node.DetectionParser).setIouThreshold(0.5)

    box_processing = p.create(BoxProcessingNode)

    # Pair the cloud and detections with their original, undistorted RGB frame.
    sync = p.create(dai.node.Sync)
    sync.setRunOnHost(True)
    # PointCloud keeps the depth timestamp, which can trail RGB by a few ms.
    sync.setSyncThreshold(timedelta(seconds=0.5 / args.fps_limit))
    sync.setSyncAttempts(-1)
    pcl.outputPointCloud.link(sync.inputs["pcl"])
    color_output.link(sync.inputs["rgb"])
    nn.out.link(sync.inputs["detections"])
    sync.out.link(box_processing.inputSynced)

    visualizer.addTopic("Video Stream", box_processing.outputRGB, "images")
    visualizer.addTopic("Box Detections", box_processing.outputANN, "images")
    visualizer.addTopic("Cuboid Fit", box_processing.outputANNCuboid, "images")
    visualizer.addTopic("Pointcloud", pcl.outputPointCloud, "point_clouds")

    logger.info("Pipeline created.")
    p.start()
    logger.info("Pipeline started.")
    visualizer.registerPipeline(p)

    while p.isRunning():
        key = visualizer.waitKey(1)
        if key == ord("q"):
            logger.info("Got q key from the remote connection!")
            break
