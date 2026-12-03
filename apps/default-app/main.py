import logging
import signal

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
DEFAULT_RESOLUTION = (1280, 800)


def get_default_resolution(feature):
    """Choose the same per-sensor camera mode as depthai-core's cam_test."""
    configs = [
        config for config in feature.configs if config.width > 0 and config.height > 0
    ]
    if configs:
        configs.sort(
            key=lambda config: (
                config.width * config.height,
                config.width,
                config.height,
            )
        )
        bounded = [
            config
            for config in configs
            if config.width <= DEFAULT_RESOLUTION[0]
            and config.height <= DEFAULT_RESOLUTION[1]
        ]
        selected = bounded[-1] if bounded else configs[0]
        return selected.width, selected.height

    if feature.width > 0 and feature.height > 0:
        return (
            min(feature.width, DEFAULT_RESOLUTION[0]),
            min(feature.height, DEFAULT_RESOLUTION[1]),
        )
    return DEFAULT_RESOLUTION


def get_preview_resolution(feature, platform):
    resolution = get_default_resolution(feature)
    if platform == dai.Platform.RVC2:
        # The RVC2 H.264 encoder requires width / height multiples of 32 / 8.
        return resolution[0] // 32 * 32, resolution[1] // 8 * 8
    return resolution


with dai.Pipeline(device) as pipeline:
    logger.info("Creating pipeline at %s FPS...", args.fps)

    def addEncodedTopic(topic, frame, group):
        encoder = pipeline.create(dai.node.VideoEncoder).build(
            frame,
            frameRate=args.fps,
            profile=dai.VideoEncoderProperties.Profile.H264_MAIN,
        )
        visualizer.addTopic(topic, encoder.out, group=group)

    platform = device.getPlatform()
    cameraFeatures = sorted(
        device.getConnectedCameraFeatures(), key=lambda feature: feature.socket.name
    )
    colorFeatures = [
        feature
        for feature in cameraFeatures
        if feature.supportedTypes[0] == dai.CameraSensorType.COLOR
    ]
    rgbSocket = next(
        (f.socket for f in colorFeatures if f.socket == dai.CameraBoardSocket.CAM_A),
        colorFeatures[0].socket if colorFeatures else None,
    )
    stereoPairs = device.getStereoPairs()
    stereoLeft = stereoPairs[0].left if stereoPairs else None
    rgbFeature = next(
        (feature for feature in colorFeatures if feature.socket == rgbSocket), None
    )
    rgbResolution = (
        get_preview_resolution(rgbFeature, platform) if rgbFeature is not None else None
    )
    alignDepth = (
        bool(stereoPairs)
        and rgbSocket is not None
        and rgbSocket != stereoLeft
        and rgbResolution[0] % 16 == 0
    )
    depthOnRgb = alignDepth or (stereoLeft is not None and rgbSocket == stereoLeft)
    if (
        stereoPairs
        and rgbResolution is not None
        and rgbSocket != stereoLeft
        and not alignDepth
    ):
        logger.info(
            "Keeping native stereo depth: %s preview width %s is not a multiple of 16",
            rgbSocket.name,
            rgbResolution[0],
        )
    rgbPreview = None

    if rgbSocket is not None:
        model_description = dai.NNModelDescription.fromYamlFile(
            f"yolov6_nano_r2_coco.{platform.name}.yaml"
        )
        nn_archive = dai.NNArchive(dai.getModelFromZoo(model_description))
        # Wire the existing RGB preview into the detector to avoid another camera output.
        detector = pipeline.create(dai.node.DetectionNetwork)
        if platform == dai.Platform.RVC2:
            detector.setNNArchive(nn_archive, numShaves=4)
        else:
            detector.setNNArchive(nn_archive)

    logger.info("Connected camera sensors:")
    for feature in cameraFeatures:
        sensorType = feature.supportedTypes[0]
        topic = f"{feature.socket.name} ({feature.sensorName})"
        logger.info(
            "  %s: %s, %sx%s", topic, sensorType.name, feature.width, feature.height
        )

        if sensorType == dai.CameraSensorType.TOF:
            # Depth may create a ToF node; publish its sensor stream after wiring it.
            continue
        elif sensorType == dai.CameraSensorType.THERMAL:
            thermal = pipeline.create(dai.node.Thermal).build(feature.socket)
            visualizer.addTopic(
                f"{topic} Thermal", thermal.color, group=feature.socket.name
            )
        elif sensorType in (dai.CameraSensorType.COLOR, dai.CameraSensorType.MONO):
            sensorResolution = get_default_resolution(feature)
            resolution = get_preview_resolution(feature, platform)
            logger.info(
                "  %s preview: %sx%s (selected sensor mode %sx%s)",
                feature.socket.name,
                *resolution,
                *sensorResolution,
            )
            camera = pipeline.create(dai.node.Camera)
            camera.setSensorType(sensorType)
            camera.build(feature.socket, sensorFps=args.fps)
            preview = camera.requestOutput(
                resolution,
                type=dai.ImgFrame.Type.NV12,
                resizeMode=dai.ImgResizeMode.CROP,
                enableUndistortion=depthOnRgb and feature.socket == rgbSocket,
            )
            if feature.socket == rgbSocket:
                rgbPreview = preview
            addEncodedTopic(topic, preview, feature.socket.name)

            if feature.socket == rgbSocket:
                nnInput = pipeline.create(dai.node.ImageManip)
                nnInput.initialConfig.setOutputSize(
                    *NN_DIMENSIONS, dai.ImageManipConfig.ResizeMode.STRETCH
                )
                nnInput.initialConfig.setFrameType(
                    dai.ImgFrame.Type.BGR888p
                    if platform == dai.Platform.RVC2
                    else dai.ImgFrame.Type.BGR888i
                )
                nnInput.setMaxOutputFrameSize(NN_DIMENSIONS[0] * NN_DIMENSIONS[1] * 3)
                preview.link(nnInput.inputImage)

                nnInput.out.link(detector.input)
                logger.info("YOLO camera: %s", feature.socket.name)
        else:
            logger.warning("Unsupported sensor type on %s: %s", topic, sensorType)

    if rgbSocket is None:
        logger.info("No color camera available; YOLO is disabled.")
    else:
        visualizer.addTopic(
            f"{rgbSocket.name} Detections", detector.out, group=rgbSocket.name
        )

    # Depth reuses the Camera nodes above and selects a calibrated stereo pair.
    if stereoPairs:
        logger.info(
            "Stereo pair: %s, %s", stereoPairs[0].left.name, stereoPairs[0].right.name
        )
        if device.getIrDrivers() and not device.setIrLaserDotProjectorIntensity(1):
            logger.warning("Failed to enable IR laser dot projector.")
        depth = pipeline.create(dai.node.Depth).build(fps=args.fps)
        # Native depth is already in the left camera's rectified frame. Aligning
        # it back to that socket can cause zero-baseline rectification on RVC4.
        if alignDepth:
            depth.setAlignTo(rgbPreview)
        coloredDepth = pipeline.create(ApplyDepthColormap).build(depth.depth)
        coloredDepth.setColormap(cv2.COLORMAP_JET)
        visualizer.addTopic(
            "Depth",
            coloredDepth.out,
            group=rgbSocket.name if depthOnRgb else "Depth",
        )
    else:
        logger.info("No calibrated stereo pair available; stereo depth is disabled.")

    tofNodes = {
        node.tofBaseNode.getBoardSocket(): node
        for node in pipeline.getAllNodes()
        if isinstance(node, dai.node.ToF)
    }
    for feature in cameraFeatures:
        if feature.supportedTypes[0] != dai.CameraSensorType.TOF:
            continue
        tof = tofNodes.get(feature.socket)
        if tof is None:
            tof = pipeline.create(dai.node.ToF).build(feature.socket)
        coloredToF = pipeline.create(ApplyDepthColormap).build(tof.depth)
        coloredToF.setColormap(cv2.COLORMAP_JET)
        visualizer.addTopic(
            f"{feature.socket.name} ({feature.sensorName}) ToF depth",
            coloredToF.out,
            group=feature.socket.name,
        )

    imuType = device.getConnectedIMU()
    if imuType and imuType != "NONE":
        logger.info("IMU: %s", imuType)
        imu = pipeline.create(dai.node.IMU)
        imu.enableIMUSensor(
            [dai.IMUSensor.ACCELEROMETER_RAW, dai.IMUSensor.GYROSCOPE_RAW], 100
        )
        imu.setBatchReportThreshold(10)
        imu.setMaxBatchReports(20)
        visualizer.addTopic("IMU", imu.out)
    else:
        logger.info("No IMU detected.")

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
