import logging

import depthai as dai
from utils.arguments import initialize_argparser
from depthai_nodes.node import ApplyDepthColormap
import cv2

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

_, args = initialize_argparser()

color_resolution = (1920, 1080)

visualizer = dai.RemoteConnection(httpPort=8082)
device = dai.Device(dai.DeviceInfo(args.device)) if args.device else dai.Device()
logger.info("Device Information:  %s", device.getDeviceInfo())

logger.info(device.getConnectedCameraFeatures())

with dai.Pipeline(device) as pipeline:
    logger.info("Creating pipeline...")

    color = pipeline.create(dai.node.Camera).build(dai.CameraBoardSocket.CAM_A)
    left = pipeline.create(dai.node.Camera).build(dai.CameraBoardSocket.CAM_B)
    right = pipeline.create(dai.node.Camera).build(dai.CameraBoardSocket.CAM_C)

    color_output = color.requestOutput(
        color_resolution, dai.ImgFrame.Type.NV12, fps=args.fps_limit
    )
    left_output = left.requestOutput(
        size=(640, 480), type=dai.ImgFrame.Type.NV12, fps=args.fps_limit
    )
    right_output = right.requestOutput(
        size=(640, 480), type=dai.ImgFrame.Type.NV12, fps=args.fps_limit
    )

    depth = pipeline.create(dai.node.Depth)
    depth.build(dai.node.Depth.Algorithm.AUTO, fps=args.fps_limit, size=(640, 480))

    depth_parser = pipeline.create(ApplyDepthColormap).build(depth.depth)
    depth_parser.setColormap(cv2.COLORMAP_JET)

    encoder = pipeline.create(dai.node.VideoEncoder)
    encoder.setDefaultProfilePreset(
        args.fps_limit, dai.VideoEncoderProperties.Profile.H264_MAIN
    )
    color_output.link(encoder.input)

    visualizer.addTopic("Color", encoder.out, "images")
    visualizer.addTopic("Depth", depth_parser.out, "images")
    visualizer.addTopic("Left", left_output, "images")
    visualizer.addTopic("Right", right_output, "images")

    logger.info("Pipeline created.")
    pipeline.start()
    logger.info("Pipeline started.")
    visualizer.registerPipeline(pipeline)

    while pipeline.isRunning():
        key = visualizer.waitKey(1)
        if key == ord("q"):
            logger.info("Got q key from the remote connection!")
            break
