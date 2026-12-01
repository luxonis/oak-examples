import logging
import os
import depthai as dai
from pathlib import Path
from depthai_nodes.runtime import serve_frontend
from utils.arguments import initialize_argparser

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

_, args = initialize_argparser()

with serve_frontend(
    args.frontend_dir
    or os.environ.get("OAKAPP_STATIC_FRONTEND_PATH")
    or Path(__file__).resolve().parent / "frontend" / "dist",
    host=args.ip or "127.0.0.1",
    port=args.port
    if args.port is not None
    else int(os.environ.get("OAKAPP_STATIC_FRONTEND_PORT") or 8082),
    enabled=not args.no_frontend,
):
    device = dai.Device(dai.DeviceInfo(args.device)) if args.device else dai.Device()
    visualizer = dai.RemoteConnection(serveFrontend=False)

    with dai.Pipeline(device) as pipeline:
        cam = pipeline.create(dai.node.Camera).build()
        raw_stream = cam.requestOutput(
            (640, 400), dai.ImgFrame.Type.NV12, fps=args.fps_limit or 30
        )
        visualizer.addTopic("Raw Stream", raw_stream)

        def custom_service(message):
            logger.info("Received message: %s", message)
            return {"response": "Message received"}

        visualizer.registerService("Message Service", custom_service)
        pipeline.start()
        logger.info("Pipeline started.")

        while pipeline.isRunning():
            key_pressed = visualizer.waitKey(1)
            if key_pressed == ord("q"):
                break

        pipeline.stop()
