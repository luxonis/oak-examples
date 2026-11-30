import logging

import os
import depthai as dai
from pathlib import Path
from frontend_server import FrontendServer
from utils.arguments import initialize_argparser

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

_, args = initialize_argparser()

FRONTEND_DIRECTORY = Path(os.environ["OAKAPP_STATIC_FRONTEND_PATH"])
IP = args.ip or "localhost"
PORT = args.port or 8082

frontend_server = FrontendServer(IP, PORT, FRONTEND_DIRECTORY)
logger.info(f"Serving frontend at http://{IP}:{PORT}")
frontend_server.start()

device = dai.Device(dai.DeviceInfo(args.device)) if args.device else dai.Device()
visualizer = dai.RemoteConnection(serveFrontend=False)

with dai.Pipeline(device) as pipeline:
    cam = pipeline.create(dai.node.Camera).build()
    raw_stream = cam.requestOutput(
        (640, 400), dai.ImgFrame.Type.NV12, fps=30 or args.fps_limit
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
