import logging

import depthai as dai
from depthai_nodes.node import ParsingNeuralNetwork
from utils.arguments import initialize_argparser

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

_, args = initialize_argparser()

visualizer = dai.RemoteConnection(httpPort=8082)
device = dai.Device(dai.DeviceInfo(args.device)) if args.device else dai.Device()
platform = device.getPlatform()


with dai.Pipeline(device) as pipeline:
    cam = pipeline.create(dai.node.Camera).build(dai.CameraBoardSocket.CAM_A)
    cam_out = cam.requestOutput(
        size=(812, 608), fps=args.fps_limit, type=dai.ImgFrame.Type.NV12
    )

    model_description = dai.NNModelDescription.fromYamlFile(
        f"yolov6_nano_r2_coco.{platform.name}.yaml"
    )
    nn_archive = dai.NNArchive(dai.getModelFromZoo(model_description))

    output_type = (
        dai.ImgFrame.Type.BGR888i
        if platform == dai.Platform.RVC4
        else dai.ImgFrame.Type.BGR888p
    )

    img_manip = pipeline.create(dai.node.ImageManip)
    img_manip.initialConfig.setOutputSize(
        nn_archive.getInputWidth(),
        nn_archive.getInputHeight(),
        dai.ImageManipConfig.ResizeMode.CENTER_CROP,
    )
    img_manip.initialConfig.setFrameType(output_type)
    cam_out.link(img_manip.inputImage)

    nn = pipeline.create(ParsingNeuralNetwork).build(img_manip.out, nn_archive)

    visualizer.addTopic("Resized", nn.passthrough, "images")
    visualizer.addTopic("Visualizations", nn.out, "images")

    logger.info("Pipeline created.")

    pipeline.start()
    logger.info("Pipeline started.")
    visualizer.registerPipeline(pipeline)

    while pipeline.isRunning():
        key = visualizer.waitKey(1)
        if key == ord("q"):
            logger.info("Got q key from the remote connection!")
            break
