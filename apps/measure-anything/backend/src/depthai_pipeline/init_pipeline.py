import os
import sys
from datetime import timedelta

import cv2
import depthai as dai
from depthai_nodes.node import (
    ApplyDepthColormap,
    MeasureAnythingDetector,
    MeasureAnythingDimensioner,
    PlaneCalibrationConfig,
    SupportPlaneCalibrator,
)
from measurement.storage_node import StorageHostNode
from util.replay import load_replay_calibration

from depthai_pipeline.geometry import DEPTH_SIZE
from depthai_pipeline.nodes import BenchmarkLogger, MeasurementController
from depthai_pipeline.preview import PreviewRendererNode

RGB_SIZE = (2000, 1500)
MONO_SIZE = (1280, 800)
DEFAULT_FPS = 12


def _host_benchmark(pipeline):
    benchmark = pipeline.create(dai.node.BenchmarkIn)
    benchmark.setRunOnHost(True)
    benchmark.sendReportEveryNMessages(1)
    benchmark.logReportsAsWarnings(False)
    return benchmark


def init_pipeline(pipeline, fps, evidence, store, workers=1):
    if workers > 1:
        cv2.setNumThreads(0 if sys.platform == "darwin" else 1)
    replay_calibration = load_replay_calibration(os.environ.get("DEPTHAI_REPLAY"))
    profile = {
        "configured_fps": fps,
        "detector_workers": workers,
        "rgb": RGB_SIZE,
        "left": MONO_SIZE,
        "right": MONO_SIZE,
        "depth": DEPTH_SIZE,
        "depth_source": "Depth (default configuration)",
        "depth_alignment": "undistorted RGB 768 x 480",
        "depth_axial_convention": "target_camera_axial_z",
        "images": "unrectified",
        "opencv_threads": cv2.getNumThreads(),
    }
    controller = pipeline.create(
        MeasurementController,
        profile=profile,
        evidence=evidence,
        store=store,
        workers=workers,
    )
    storage = pipeline.create(StorageHostNode, store=store)
    controller.history_jobs.link(storage.inputJobs)
    storage.outSaved.link(controller.events["saved"])
    streams = {}
    for role, socket in (
        ("color", dai.CameraBoardSocket.CAM_A),
        ("left", dai.CameraBoardSocket.CAM_B),
        ("right", dai.CameraBoardSocket.CAM_C),
    ):
        camera = pipeline.create(dai.node.Camera).build(socket, sensorFps=fps)
        streams[role] = camera.requestOutput(
            RGB_SIZE if role == "color" else MONO_SIZE,
            dai.ImgFrame.Type.NV12 if role == "color" else dai.ImgFrame.Type.GRAY8,
            fps=fps,
            enableUndistortion=False,
        )
        if role == "color":
            depth_target = camera.requestOutput(
                DEPTH_SIZE,
                dai.ImgFrame.Type.NV12,
                resizeMode=dai.ImgResizeMode.STRETCH,
                fps=fps,
                enableUndistortion=True,
            )
    depth = pipeline.create(dai.node.Depth).build(fps=fps)
    align = pipeline.create(dai.node.ImageAlign)
    align.input.setBlocking(True)
    depth.depth.link(align.input)
    profile["depth_requested_algorithm"] = str(depth.getRequestedAlgorithm())
    profile["depth_algorithm"] = str(depth.getResolvedAlgorithm())
    profile["depth_config"] = str(depth.getResolvedConfig())
    depth_target.link(align.inputAlignTo)
    cloud = pipeline.create(dai.node.PointCloud)
    cloud.initialConfig.setOrganized(True)
    cloud.initialConfig.setLengthUnit(dai.LengthUnit.MILLIMETER)
    cloud.initialConfig.setTargetCoordinateSystem(dai.CameraBoardSocket.CAM_A)
    if replay_calibration is not None:
        cloud.setRunOnHost(True)
        cloud.setDeviceCalibration(
            replay_calibration.device_id, replay_calibration.calibration
        )
    align.outputAligned.link(cloud.inputDepth)
    streams["depth"] = align.outputAligned
    streams["pointCloud"] = cloud.outputPointCloud
    scene = pipeline.create(dai.node.Sync)
    scene.setRunOnHost(True)
    scene.setTimestampSource(dai.node.Sync.TimestampSource.DEVICE)
    scene.setSyncThreshold(timedelta(seconds=0.5 / fps))
    scene.setSyncAttempts(-1)
    for name, output in streams.items():
        output.link(scene.inputs[name])
    scene.out.link(controller.events["scene"])
    imu = pipeline.create(dai.node.IMU)
    imu.enableIMUSensor(dai.IMUSensor.ACCELEROMETER_UNCALIBRATED, 100)
    imu_batch_size = min(50, max(10, round(100 / fps)))
    imu.setBatchReportThreshold(imu_batch_size)
    imu.setMaxBatchReports(2 * imu_batch_size)
    imu.out.link(controller.events["imu"])
    calibrator = pipeline.create(SupportPlaneCalibrator).build(
        controller.calibration_cloud,
        controller.imu,
        DEPTH_SIZE,
        config=PlaneCalibrationConfig(max_calibration_attempts=12),
    )
    controller.control.link(calibrator.inputControl)
    calibrator.out.link(controller.events["calibration"])
    calibrator.verificationOutput.link(controller.events["verification"])
    detector = pipeline.create(MeasureAnythingDetector).build(
        *(
            controller.detector_streams[name]
            for name in ("cloud", "color", "left", "right")
        ),
        numWorkers=workers,
    )
    detector.inputConfig.setMaxSize(1)
    detector.inputConfig.setBlocking(True)
    controller.detector_config_input = detector.inputConfig
    controller.config.link(detector.inputConfig)
    dimensioner = pipeline.create(MeasureAnythingDimensioner).build(detector.out)
    detector.out.link(controller.events["detections"])
    dimensioner.out.link(controller.events["measurements"])
    logger = pipeline.create(
        BenchmarkLogger, record_benchmark=controller.record_benchmark
    )
    for prefix, output in (
        ("detector", detector.out),
        ("dimensioner", dimensioner.out),
    ):
        benchmark = _host_benchmark(pipeline)
        output.link(benchmark.input)
        output.link(logger.events[prefix + "_message"])
        benchmark.report.link(logger.events[prefix + "_report"])
    preview = pipeline.create(
        PreviewRendererNode, current_generation=lambda: controller.session.generation
    )
    controller.preview_jobs.link(preview.inputFrames)
    colormap = pipeline.create(ApplyDepthColormap).build(preview.depthToColorize)
    colormap.out.link(preview.inputColoredDepth)
    controller.annotations = preview.annotations
    encoder = pipeline.create(dai.node.VideoEncoder).build(
        input=preview.out,
        frameRate=fps,
        profile=dai.VideoEncoderProperties.Profile.H264_MAIN,
        keyframeFrequency=max(1, round(fps)),
    )
    controller.encoded_video = encoder.out
    return controller
