from pathlib import Path
import os
import logging
import signal

import depthai as dai
from depthai_nodes.runtime import serve_frontend
from depthai_nodes.node import ApplyDepthColormap
import cv2

from utils.arguments import initialize_argparser
from utils.point_tracker import PointTracker

logger = logging.getLogger(__name__)
shutdown_requested = False


def _handle_shutdown_signal(_signum, _frame):
    global shutdown_requested
    logger.info("Application received a stop signal. Stopping the app...")
    shutdown_requested = True


signal.signal(signal.SIGINT, _handle_shutdown_signal)
signal.signal(signal.SIGTERM, _handle_shutdown_signal)

logging.basicConfig(level=logging.INFO)

_, args = initialize_argparser()

with serve_frontend(
    args.frontend_dir or Path(__file__).resolve().parents[2] / "frontend" / "dist",
    enabled=not args.no_frontend and not os.environ.get("OAKAPP_STATIC_FRONTEND_PORT"),
):
    visualizer = dai.RemoteConnection(serveFrontend=False)
    device = dai.Device(dai.DeviceInfo(args.device)) if args.device else dai.Device()

    platform = device.getPlatformAsString()

    if args.fps_limit is None:
        args.fps_limit = 15
        logger.info(
            f"\nFPS limit set to {args.fps_limit} for {platform} platform. If you want to set a custom FPS limit, use the --fps_limit flag.\n"
        )

    FRAME_WIDTH = 640
    FRAME_HEIGHT = 400

    with dai.Pipeline(device) as pipeline:
        logger.info("Creating pipeline...")

        cam = pipeline.create(dai.node.Camera).build(
            boardSocket=dai.CameraBoardSocket.CAM_A
        )
        cam_out = cam.requestOutput(
            size=(FRAME_WIDTH, FRAME_HEIGHT),
            type=dai.ImgFrame.Type.RGB888i,
            fps=args.fps_limit,
            enableUndistortion=True,
        )

        depth = pipeline.create(dai.node.Depth)
        config = (
            {"config": dai.DeviceModelZoo.__members__[args.depth_model]}
            if args.depth_model
            else {}
        )
        depth.build(
            dai.node.Depth.Algorithm.__members__[args.depth_backend],
            fps=args.fps_limit,
            size=(FRAME_WIDTH, FRAME_HEIGHT),
            **config,
        )
        depth.setAlignTo(cam_out)

        coloredDepth = pipeline.create(ApplyDepthColormap).build(depth.depth)
        logger.info(
            "Depth: %s (%s)", depth.getResolvedAlgorithm(), depth.getResolvedConfig()
        )
        coloredDepth.setColormap(cv2.COLORMAP_JET)

        point_tracker = pipeline.create(
            PointTracker, frame_width=FRAME_WIDTH, frame_height=FRAME_HEIGHT
        ).build(cam_out, depth.depth)

        def point_selection_service(clicks: dict):
            if clicks.get("clear"):
                point_tracker.clear_points()
                return {"ok": True, "cleared": True, "point_count": 0}

            try:
                x = float(clicks["x"])
                y = float(clicks["y"])
            except Exception as e:
                return {"ok": False, "error": f"bad payload: {e}"}

            point_tracker.add_point(x, y)
            return {"ok": True}

        def clear_points_service(data: dict):
            point_tracker.clear_points()
            return {"ok": True, "cleared": True}

        def get_distance_service(data: dict):
            distance_data = point_tracker.get_latest_distance()
            return {"ok": True, **distance_data}

        def toggle_tracking_service(data: dict):
            """Toggle tracking mode on/off"""
            current_mode = point_tracker.mode["name"]
            if current_mode == "tracking":
                point_tracker.set_mode(3)  # Switch to static mode
                new_mode = "static"
            else:
                point_tracker.set_mode(1)  # Switch to tracking mode
                new_mode = "tracking"

            return {
                "ok": True,
                "mode": new_mode,
                "tracking_enabled": new_mode == "tracking",
            }

        def get_tracking_status_service(data: dict):
            """Get current tracking status"""
            return {
                "ok": True,
                "mode": point_tracker.mode["name"],
                "tracking_enabled": point_tracker.mode["name"] == "tracking",
            }

        visualizer.registerService("Selection Service", point_selection_service)
        visualizer.registerService("Clear Points Service", clear_points_service)
        visualizer.registerService("Get Distance Service", get_distance_service)
        visualizer.registerService("Toggle Tracking Service", toggle_tracking_service)
        visualizer.registerService(
            "Get Tracking Status Service", get_tracking_status_service
        )

        visualizer.addTopic("Video", cam_out, "images")
        visualizer.addTopic("Depth", coloredDepth.out, "images")
        visualizer.addTopic(
            "Point Annotations", point_tracker.output_annotations, "images"
        )

        logger.info("Pipeline created.")
        pipeline.start()
        logger.info("Pipeline started.")

        visualizer.registerPipeline(pipeline)

        while pipeline.isRunning():
            if shutdown_requested:
                pipeline.stop()
                break
            pipeline.processTasks()
            key = visualizer.waitKey(1)
            if key == ord("q"):
                logger.info("Got q key. Exiting...")
                break
