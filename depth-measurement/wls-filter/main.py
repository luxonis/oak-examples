import logging

import depthai as dai
from utils.host_wls_filter import WLSFilter
from utils.disparity_units import get_disparity_scale
from utils.arguments import initialize_argparser

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

_, args = initialize_argparser()

LR_CHECK = False  # Better handling for occlusions

visualizer = dai.RemoteConnection(httpPort=8082)
device = dai.Device(dai.DeviceInfo(args.device)) if args.device else dai.Device()
with dai.Pipeline(device) as pipeline:
    logger.info("Creating pipeline...")

    left = pipeline.create(dai.node.Camera).build(dai.CameraBoardSocket.CAM_B)
    left_out = left.requestOutput(size=(640, 400), type=dai.ImgFrame.Type.NV12)

    right = pipeline.create(dai.node.Camera).build(dai.CameraBoardSocket.CAM_C)
    right_out = right.requestOutput(size=(640, 400), type=dai.ImgFrame.Type.NV12)

    stereo = pipeline.create(dai.node.StereoDepth).build(left=left_out, right=right_out)
    stereo.initialConfig.setConfidenceThreshold(255)
    stereo.initialConfig.setMedianFilter(dai.StereoDepthConfig.MedianFilter.KERNEL_5x5)
    stereo.setRectifyEdgeFillColor(
        0
    )  # Black, to better see the cutout from rectification (black stripe on the edges)
    stereo.setLeftRightCheck(LR_CHECK)
    stereo.setSubpixel(False)
    stereo.setDefaultProfilePreset(dai.node.StereoDepth.PresetMode.DEFAULT)
    stereo.setDepthAlign(dai.CameraBoardSocket.CAM_C)

    calib = device.readCalibration()
    stereo.setDisparityToDepthUseSpecTranslation(False)
    baseline = calib.getBaselineDistance(
        dai.CameraBoardSocket.CAM_B,
        dai.CameraBoardSocket.CAM_C,
        useSpecTranslation=False,
        unit=dai.LengthUnit.MILLIMETER,
    )
    config = stereo.initialConfig
    disparity_scale = get_disparity_scale(config, device.getPlatform())
    # Both paths start with the same encoded disparity, before display scaling.
    native = pipeline.create(dai.node.ImageFilters)
    native.setRunOnHost(True)
    # Thresholds use encoded disparity units. Allow a 1% step across a surface.
    delta = max(1, min(255, round(config.getMaxDisparity() / 100)))
    speckle = dai.node.ImageFilters.SpeckleFilterParams()
    speckle.enable = True
    speckle.differenceThreshold = delta
    temporal = dai.node.ImageFilters.TemporalFilterParams()
    temporal.enable = True
    temporal.delta = delta
    spatial = dai.node.ImageFilters.SpatialFilterParams()
    spatial.enable = True
    spatial.delta = delta
    native.initialConfig.filterParams = [
        speckle,
        temporal,
        spatial,
        dai.node.ImageFilters.MedianFilterParams.KERNEL_3x3,
    ]
    stereo.disparity.link(native.input)

    wls_filter = pipeline.create(WLSFilter).build(
        native_disparity=native.output,
        disparity=stereo.disparity,
        rectified_right=stereo.rectifiedRight,
        max_disparity=stereo.initialConfig.getMaxDisparity(),
        baseline_mm=baseline,
        disparity_scale=disparity_scale,
    )

    visualizer.addTopic("Rectified Right", stereo.rectifiedRight, "input")
    visualizer.addTopic("Disparity", wls_filter.input_color, "input")
    visualizer.addTopic("WLS Colored Disparity", wls_filter.wls_color, "wls")
    visualizer.addTopic("ImageFilters Disparity", wls_filter.native_color, "native")
    visualizer.addTopic("WLS Annotations", wls_filter.annotations, "wls")
    visualizer.addTopic("WLS Raw Depth", wls_filter.depth_frame, "wls")
    visualizer.addTopic("WLS Filtered Disparity", wls_filter.filtered_disp, "wls")

    logger.info("Pipeline created.")
    pipeline.start()
    logger.info("Pipeline started.")
    visualizer.registerPipeline(pipeline)

    while pipeline.isRunning():
        key = visualizer.waitKey(1)
        if key == ord("q"):
            logger.info("Got q key from the remote connection!")
            break
        else:
            wls_filter.handle_key(key)
