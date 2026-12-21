#!/usr/bin/env python3
import errno
import logging
import math
import os
from contextlib import ExitStack
from pathlib import Path
from typing import Optional

import depthai as dai
from depthai_nodes.runtime import serve_frontend

from utils.arguments import initialize_argparser
from utils.board_config import resolve_mounting
from utils.calibrator_node import IMU_RATE_HZ, ImuCalibrator
from utils.device_info import camera_setup_for, recording_camera

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

FRAME_RATE = 20


def _positive(value) -> Optional[float]:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if math.isfinite(number) and number > 0 else None


_, args = initialize_argparser()

# Standalone (RVC4): the OAK agent serves the static frontend.
frontend = serve_frontend(
    args.frontend_dir or Path(__file__).resolve().parent / "frontend" / "dist",
    enabled=not args.no_frontend and not os.environ.get("OAKAPP_STATIC_FRONTEND_PORT"),
)
with ExitStack() as stack:
    try:
        stack.enter_context(frontend)
    except OSError as e:
        if e.errno != errno.EADDRINUSE:
            raise
        raise SystemExit(
            "Port 8082 is in use. Stop the other app first; one paused with Ctrl+Z still holds the port."
        )
    visualizer = dai.RemoteConnection(serveFrontend=False)
    device = dai.Device(dai.DeviceInfo(args.device)) if args.device else dai.Device()

    imu_name = device.getConnectedIMU()
    if imu_name in ("", "NONE"):
        raise SystemExit("This device has no IMU.")
    calibration = device.readCalibration2()
    mounting = resolve_mounting(calibration, imu_name, args.board_config)
    logger.info("IMU: %s, mounting from %s", imu_name, mounting.source)
    socket = args.camera or recording_camera(device, calibration, mounting.socket)
    mounting = mounting.in_camera(calibration, socket)
    camera_setup = camera_setup_for(device, calibration, socket)
    logger.info("Recording the target with %s at %s", socket.name, camera_setup.size)

    with dai.Pipeline(device) as pipeline:
        camera = pipeline.create(dai.node.Camera).build(socket)
        if camera_setup.lens_position is not None:
            # Autofocus would move the lens away from where the intrinsics were calibrated.
            camera.initialControl.setManualFocus(camera_setup.lens_position)
            logger.info(
                "Locked %s manual focus to calibrated lens position %d",
                socket.name,
                camera_setup.lens_position,
            )
        # H.264 keeps the link free for the IMU: raw NV12 frames delayed IMU packets by ~2 s on RVC4.
        encoder = pipeline.create(dai.node.VideoEncoder)
        encoder.setDefaultProfilePreset(
            15, dai.VideoEncoderProperties.Profile.H264_MAIN
        )
        preview = (
            640,
            round(640 * camera_setup.size[1] / camera_setup.size[0] / 2) * 2,
        )
        camera.requestOutput(preview, dai.ImgFrame.Type.NV12, fps=15).link(
            encoder.input
        )
        visualizer.addTopic("Camera", encoder.out)
        # Full field of view at the calibrated aspect ratio, for the target detection.
        frames = camera.requestOutput(
            camera_setup.size, dai.ImgFrame.Type.GRAY8, fps=FRAME_RATE
        )

        imu = pipeline.create(dai.node.IMU)
        # RAW streams are in the sensor-native frame, so the stored extrinsics and calibration do not bias the fit.
        # No magnetometer: packets come at the rate of the slowest sensor, which would decimate the gyroscope.
        imu.enableIMUSensor(
            [dai.IMUSensor.ACCELEROMETER_RAW, dai.IMUSensor.GYROSCOPE_RAW], IMU_RATE_HZ
        )
        imu.setBatchReportThreshold(10)
        imu.setMaxBatchReports(10)

        calibrator = pipeline.create(ImuCalibrator).build(
            imu.out,
            frames,
            device,
            mounting,
            camera_setup,
            args.output_dir,
            args.capture_seconds,
        )
        visualizer.registerService(
            "IMU State", lambda request: calibrator.state(int(request.get("since", 0)))
        )
        visualizer.registerService(
            "IMU Action",
            lambda request: calibrator.action(
                str(request.get("action")),
                _positive(request.get("tagCm")),
                str(request.get("target", "")),
            ),
        )

        pipeline.start()
        logger.info("Pipeline started.")
        visualizer.registerPipeline(pipeline)

        while pipeline.isRunning():
            if visualizer.waitKey(1) == ord("q"):
                break
