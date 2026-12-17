import logging

import depthai as dai
from utils.arguments import initialize_argparser

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

_, args = initialize_argparser()

IMG_SHAPE = (640, 400)

visualizer = dai.RemoteConnection(httpPort=8082)
device = dai.Device(dai.DeviceInfo(args.device)) if args.device else dai.Device()
if device.getIrDrivers() and not device.setIrLaserDotProjectorIntensity(1):
    logger.warning("Failed to enable IR laser dot projector.")
with dai.Pipeline(device) as pipeline:
    logger.info("Creating pipeline...")

    if args.mono:
        cam_node = pipeline.create(dai.node.Camera).build(dai.CameraBoardSocket.CAM_C)
    else:
        cam_node = pipeline.create(dai.node.Camera).build(dai.CameraBoardSocket.CAM_A)

    cam_out = cam_node.requestOutput(
        IMG_SHAPE, type=dai.ImgFrame.Type.RGB888i, enableUndistortion=True
    )
    depth = pipeline.create(dai.node.Depth)
    depth.build(dai.node.Depth.Algorithm.AUTO, size=IMG_SHAPE)
    depth.setAlignTo(cam_out)

    pcl = pipeline.create(dai.node.PointCloud)
    pcl.initialConfig.setLengthUnit(dai.LengthUnit.MILLIMETER)
    depth.depth.link(pcl.inputDepth)
    cam_out.link(pcl.inputColor)

    visualizer.addTopic("preview", cam_out)
    visualizer.addTopic("pointcloud", pcl.outputPointCloud)

    logger.info("Pipeline created.")
    pipeline.start()
    logger.info("Pipeline started.")
    visualizer.registerPipeline(pipeline)

    while pipeline.isRunning():
        key = visualizer.waitKey(1)
        if key == ord("q"):
            logger.info("Got q key from the remote connection!")
            break
