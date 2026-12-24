import logging
import os
import signal
from pathlib import Path

import depthai as dai
from depthai_nodes.runtime import serve_frontend

from utils.arguments import initialize_argparser
from utils.calibration_app import CalibrationApp
from utils.calibration_history import CalibrationHistory

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)
shutdown_requested = False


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
    logger.info("Connected to %s (%s).", device.getProductName(), device.getDeviceId())

    # Reopen the address the user gave: discovery by device ID may not reach it.
    reopen_info = dai.DeviceInfo(args.device or device.getDeviceId())
    app = CalibrationApp(
        device,
        lambda: dai.Device(reopen_info),
        visualizer,
        CalibrationHistory(args.storage, device.getDeviceId()),
    )
    app.register_services()
    app.run(lambda: shutdown_requested)
