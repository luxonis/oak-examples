from datetime import timedelta

import depthai as dai

_DEPTH_LOWER_THRESHOLD_MM = 200
_DEPTH_UPPER_THRESHOLD_MM = 30000
_KEYPOINT_RADIUS_PX = 5
_BOX_SCALE = 1.0
_SYNC_THRESHOLD = timedelta(milliseconds=10)


def _pair_with_depth(
    pipeline: dai.Pipeline,
    detections: dai.Node.Output,
    depth: dai.Node.Output,
    calculator: dai.node.SpatialLocationCalculator,
) -> None:
    """Give the calculator a detection and the depth frame from that moment."""
    sync = pipeline.create(dai.node.Sync)
    sync.setRunOnHost(calculator.runOnHost())
    sync.setSyncThreshold(_SYNC_THRESHOLD)
    sync.setSyncAttempts(-1)
    detections.link(sync.inputs["detections"])
    depth.link(sync.inputs["depth"])

    demux = pipeline.create(dai.node.MessageDemux)
    demux.setRunOnHost(calculator.runOnHost())
    sync.out.link(demux.input)
    demux.outputs["detections"].link(calculator.inputDetections)
    demux.outputs["depth"].link(calculator.inputDepth)


def create_spatial_calculator(
    pipeline: dai.Pipeline,
    detections: dai.Node.Output,
    depth: dai.Node.Output,
) -> dai.node.SpatialLocationCalculator:
    """Give each face detection a depth from inside its box."""
    calculator = pipeline.create(dai.node.SpatialLocationCalculator)
    calculator.initialConfig.setDepthThresholds(
        _DEPTH_LOWER_THRESHOLD_MM, _DEPTH_UPPER_THRESHOLD_MM
    )
    calculator.initialConfig.setCalculationAlgorithm(
        dai.SpatialLocationCalculatorAlgorithm.AVERAGE
    )
    calculator.initialConfig.setStepSize(1)
    calculator.initialConfig.setBoundingBoxScaleFactor(_BOX_SCALE)
    calculator.initialConfig.setCalculateSpatialKeypoints(True)
    calculator.initialConfig.setKeypointRadius(_KEYPOINT_RADIUS_PX)
    calculator.initialConfig.setUseSegmentation(False)
    calculator.inputDetections.setBlocking(True)
    calculator.inputDetections.setMaxSize(1)
    calculator.inputDepth.setBlocking(True)
    calculator.inputDepth.setMaxSize(1)
    # RVC2 parses YuNet on the host. Keep depth pairing and calculation there
    # so detections do not travel back to the device.
    calculator.setRunOnHost(
        pipeline.getDefaultDevice().getPlatform() == dai.Platform.RVC2
    )
    _pair_with_depth(pipeline, detections, depth, calculator)
    return calculator
