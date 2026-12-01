#!/usr/bin/env python3
import logging
import signal
from typing import Optional

import cv2
import depthai as dai
from depthai_nodes.node import ApplyDepthColormap
from utils.arguments import initialize_argparser

logging.basicConfig(level=logging.INFO, format="%(message)s")
logger = logging.getLogger(__name__)
shutdown_requested = False


def _handle_shutdown_signal(_signum, _frame):
    global shutdown_requested
    logger.info("Application received a stop signal. Stopping the app...")
    shutdown_requested = True


signal.signal(signal.SIGINT, _handle_shutdown_signal)
signal.signal(signal.SIGTERM, _handle_shutdown_signal)

_, args = initialize_argparser()

visualizer = dai.RemoteConnection(httpPort=8082)
device = dai.Device(dai.DeviceInfo(args.device)) if args.device else dai.Device()

NN_DIMENSIONS = (512, 288)

with dai.Pipeline(device) as pipeline:
    logger.info("Creating pipeline...")
    platform = device.getPlatform()

    model_description = dai.NNModelDescription.fromYamlFile(
        f"yolov6_nano_r2_coco.{platform.name}.yaml"
    )

    nn_archive = dai.NNArchive(dai.getModelFromZoo(model_description))
    cameraNode = pipeline.create(dai.node.Camera).build(dai.CameraBoardSocket.CAM_A)

    if platform == dai.Platform.RVC2:
        detectionNetwork = pipeline.create(dai.node.DetectionNetwork)
        cameraNode.requestOutput(NN_DIMENSIONS, dai.ImgFrame.Type.BGR888p).link(
            detectionNetwork.input
        )
        detectionNetwork.setNNArchive(nn_archive, numShaves=4)
    else:
        detectionNetwork = pipeline.create(dai.node.DetectionNetwork).build(
            cameraNode.requestOutput(NN_DIMENSIONS, dai.ImgFrame.Type.BGR888i),
            nn_archive,
        )

    outputToEncode = cameraNode.requestOutput((1440, 1080), type=dai.ImgFrame.Type.NV12)
    h264Encoder = pipeline.create(dai.node.VideoEncoder)
    h264Encoder.setDefaultProfilePreset(
        30, dai.VideoEncoderProperties.Profile.H264_MAIN
    )
    outputToEncode.link(h264Encoder.input)

    # Add the remote connector topics
    visualizer.addTopic("Raw video", outputToEncode)
    visualizer.addTopic("Video H264", h264Encoder.out)
    visualizer.addTopic("Detections", detectionNetwork.out)

    # Stereo depth - only for stereo devices
    cameraFeatures = device.getConnectedCameraFeatures()

    cam_mono_1: Optional[dai.CameraBoardSocket] = None
    cam_mono_2: Optional[dai.CameraBoardSocket] = None
    for feature in cameraFeatures:
        if dai.CameraSensorType.MONO in feature.supportedTypes:
            if cam_mono_1 is None:
                cam_mono_1 = feature.socket
            else:
                cam_mono_2 = feature.socket
                break
    if cam_mono_1 and cam_mono_2:
        if device.getIrDrivers() and not device.setIrLaserDotProjectorIntensity(1):
            logger.warning("Failed to enable IR laser dot projector.")
        cam_out = cameraNode.requestOutput(
            (640, 480), type=dai.ImgFrame.Type.NV12, enableUndistortion=True
        )

        depth = pipeline.create(dai.node.Depth)
        depth.build(dai.node.Depth.Algorithm.AUTO, fps=30, size=(640, 480))
        depth.setAlignTo(cam_out)
        coloredDepth = pipeline.create(ApplyDepthColormap).build(depth.depth)
        coloredDepth.setColormap(cv2.COLORMAP_JET)
        visualizer.addTopic("Depth", coloredDepth.out)

    logger.info("Pipeline created.")
    pipeline.start()
    logger.info("Pipeline started.")
    visualizer.registerPipeline(pipeline)

    while pipeline.isRunning():
        if shutdown_requested:
            pipeline.stop()
            break
        key = visualizer.waitKey(1)
        if key == ord("q"):
            logger.info("Got q key from the remote connection!")
            break
