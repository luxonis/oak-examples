from pathlib import Path
import os
import logging
import signal

import depthai as dai
from depthai_nodes.runtime import serve_frontend
from depthai_nodes.node import (
    FrameCropper,
    MessageCollector,
    ParsingNeuralNetwork,
)
from tiling import Tiling, TileGridOverlay

from fps_control import FPSController, PipelineHealthMonitor
from params_service import CurrentParamsService
from arguments import initialize_argparser
from qr_scan import QRConfigService, QRDecoder
from tiling import TilingConfigService
from tiling.merge_img_detections import MergeImgDetections

TILING_SIZE = (3840, 2160)
OUT_SIZE = (1920, 1080)
DEFAULT_TILING_PARAMS = {
    "rows": 2,
    "cols": 2,
    "overlap": 0.2,
    "global_detection": False,
    "grid_matrix": None,
}

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)
shutdown_requested = False
MODEL_DIR = Path(__file__).resolve().parent / "depthai_models"


def _handle_shutdown_signal(_signum, _frame):
    global shutdown_requested
    logger.info("Application received a stop signal. Stopping the app...")
    shutdown_requested = True


signal.signal(signal.SIGINT, _handle_shutdown_signal)
signal.signal(signal.SIGTERM, _handle_shutdown_signal)

_, args = initialize_argparser()

with serve_frontend(
    args.frontend_dir or Path(__file__).resolve().parents[2] / "frontend" / "dist",
    enabled=not args.no_frontend and not os.environ.get("OAKAPP_STATIC_FRONTEND_PORT"),
):
    visualizer = dai.RemoteConnection(serveFrontend=False)
    device = dai.Device(dai.DeviceInfo(args.device)) if args.device else dai.Device()
    if device.getPlatform() != dai.Platform.RVC4:
        raise ValueError("QR tiling requires an RVC4 device and its bundled model.")

    with dai.Pipeline(device) as pipeline:
        pipeline.enablePipelineDebugging()
        logger.info("Creating pipeline...")

        platform = device.getPlatform()
        nn_archive = dai.NNArchive(
            dai.getModelFromZoo(
                dai.NNModelDescription.fromYamlFile(
                    MODEL_DIR / f"qrdet_nano.{platform.name}.yaml"
                )
            )
        )
        camera = pipeline.create(dai.node.Camera).build()

        rgb_nn = camera.requestOutput(TILING_SIZE, type=dai.ImgFrame.Type.BGR888i)
        rgb_display = camera.requestOutput(OUT_SIZE, type=dai.ImgFrame.Type.NV12)

        fps_controller = pipeline.create(FPSController).build(
            nn_frames=rgb_nn, display_frames=rgb_display
        )

        tiling = pipeline.create(Tiling).build(
            overlap=DEFAULT_TILING_PARAMS["overlap"],
            gridSize=(DEFAULT_TILING_PARAMS["cols"], DEFAULT_TILING_PARAMS["rows"]),
            canvasShape=TILING_SIZE,
            resizeShape=nn_archive.getInputSize(),
            resizeMode=dai.ImageManipConfig.ResizeMode.STRETCH,
            globalDetection=DEFAULT_TILING_PARAMS["global_detection"],
            gridMatrix=DEFAULT_TILING_PARAMS["grid_matrix"],
        )
        logger.debug(f"tiling ID: {tiling.id=}")

        nn_input_size = nn_archive.getInputSize()
        tiling_cropper = (
            pipeline.create(FrameCropper)
            .fromManipConfigs(
                inputManipConfigs=tiling.out,
                maxOutputFrameSize=nn_input_size[0] * nn_input_size[1] * 3,
                waitForConfig=False,
            )
            .build(
                inputImage=fps_controller.rgb_nn,
            )
        )
        logger.debug(f"tiling_cropper ID: {tiling_cropper.id=}")

        nn = pipeline.create(ParsingNeuralNetwork).build(
            input=tiling_cropper.out, nnSource=nn_archive
        )

        detections_in_display_space = pipeline.create(dai.node.Align)
        detections_in_display_space.input.setBlocking(True)
        detections_in_display_space.inputAlignTo.setWaitForMessage(False)
        nn.out.link(detections_in_display_space.input)
        fps_controller.rgb_nn.link(detections_in_display_space.inputAlignTo)

        collected_detections = pipeline.create(MessageCollector).build(
            inputData=detections_in_display_space.outputAligned,
            cameraFps=300000,
        )
        logger.debug(f"collected_detections ID: {collected_detections.id=}")

        logger.debug(
            f"detections_in_display_space ID: {detections_in_display_space.id=}"
        )

        merged_detections = pipeline.create(MergeImgDetections).build(
            input=collected_detections.out
        )
        logger.debug(f"merged_detections ID: {merged_detections.id=}")

        filtered_detections = pipeline.create(dai.node.ImgDetectionsFilter)
        filtered_detections.setRunOnHost(True)
        nms = filtered_detections.initialConfig
        nms.minConfidence = 0.3
        nms.overlapMode = dai.ImgDetectionsFilterConfig.OverlapMode.NMS
        nms.overlapIouThreshold = 0.2
        nms.suppressWithinInputs = True
        nms.sortByConfidence = True
        merged_detections.out.link(filtered_detections.inputs["tiles"])
        logger.debug(f"filtered_detections ID: {filtered_detections.id=}")

        qr_decoder = pipeline.create(QRDecoder).build(
            input_frame=fps_controller.rgb_nn,
            input_detections=filtered_detections.out,
        )
        logger.debug(f"qr_decoder ID: {qr_decoder.id=}")

        pipeline_health_monitor = pipeline.create(PipelineHealthMonitor).build(
            pipeline=pipeline,
            initial_tile_count=tiling.tileCount,
        )
        logger.debug(f"pipeline_health_monitor ID: {pipeline_health_monitor.id=}")
        pipeline_health_monitor.out.link(fps_controller.target_fps)

        tiling_service = TilingConfigService(
            tiling=tiling,
            canvas_shape=TILING_SIZE,
            resize_shape=nn_archive.getInputSize(),
            resize_mode=dai.ImageManipConfig.ResizeMode.STRETCH,
            adjust_fps_from_tile_count=pipeline_health_monitor.adjust_fps_from_tile_count,
            initial_params=DEFAULT_TILING_PARAMS,
        )
        visualizer.registerService(tiling_service.NAME, tiling_service)

        grid_overlay = pipeline.create(TileGridOverlay).build(
            input_frame=fps_controller.rgb_display,
            get_tile_positions=tiling_service.get_tile_positions,
            source_frame=fps_controller.rgb_nn,
        )
        logger.debug(f"grid_overlay ID: {grid_overlay.id=}")

        grid_manip = pipeline.create(dai.node.ImageManip)
        grid_manip.initialConfig.setOutputSize(OUT_SIZE[0], OUT_SIZE[1])
        grid_manip.initialConfig.setFrameType(dai.ImgFrame.Type.NV12)
        grid_manip.setMaxOutputFrameSize(int(OUT_SIZE[0] * OUT_SIZE[1] * 3))
        grid_overlay.out.link(grid_manip.inputImage)

        encoder = pipeline.create(dai.node.VideoEncoder)
        encoder.setDefaultProfilePreset(
            fps=30,
            profile=dai.VideoEncoderProperties.Profile.H264_MAIN,
        )
        grid_manip.out.link(encoder.input)

        visualizer.addTopic("Video", encoder.out, "images")
        visualizer.addTopic("Visualizations", qr_decoder.out, "images")

        qr_service = QRConfigService(qr_decoder=qr_decoder)
        visualizer.registerService(qr_service.NAME, qr_service)

        params_service = CurrentParamsService(
            current_tiling_params=lambda: tiling_service.current_params,
            qr_decoder=qr_decoder,
        )
        visualizer.registerService(params_service.NAME, params_service)

        logger.info("Pipeline created.")
        pipeline.start()
        logger.info("Pipeline started.")
        visualizer.registerPipeline(pipeline)
        logger.info("Pipeline running!")

        while pipeline.isRunning():
            if shutdown_requested:
                pipeline.stop()
                break
            pipeline.processTasks()
            key = visualizer.waitKey(1)
            if key == ord("q"):
                logger.info("Got 'q' key. Exiting...")
                break
