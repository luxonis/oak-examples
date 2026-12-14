import argparse
import json
import logging
import os
import signal
import sys
import threading
from pathlib import Path

import depthai as dai
from depthai_nodes.runtime import serve_frontend
from depthai_pipeline.init_pipeline import DEFAULT_FPS, init_pipeline
from measurement.history import MeasurementStore

logger = logging.getLogger(__name__)


def parse_args(standalone, argv=None):
    parser = argparse.ArgumentParser(description="Measure anything with an OAK4.")
    parser.add_argument(
        "--log-level",
        choices=("DEBUG", "INFO", "WARNING", "ERROR"),
        default=os.environ.get("MEASURE_ANYTHING_LOG_LEVEL", "INFO"),
    )
    parser.add_argument(
        "--fps",
        type=float,
        default=os.environ.get(
            "MEASURE_ANYTHING_FPS", DEFAULT_FPS if standalone else 2
        ),
        help=f"Capture rate in FPS (overrides MEASURE_ANYTHING_FPS, default 2 peripheral, {DEFAULT_FPS} standalone).",
    )
    parser.add_argument(
        "--workers",
        type=int,
        choices=range(1, 5),
        default=os.environ.get("MEASURE_ANYTHING_WORKERS", 3 if standalone else 1),
        help="Streaming detector concurrency, default 3 standalone, 1 peripheral.",
    )
    parser.add_argument("-d", "--device", help="Device ID or IP of the OAK4.")
    parser.add_argument(
        "--no-frontend", action="store_true", help="Use a separate frontend server."
    )
    parser.add_argument(
        "--frontend-dir", type=Path, help="Directory containing the built frontend."
    )
    parser.add_argument("--evidence", type=Path, help="Save local validation artifacts")
    parser.add_argument(
        "--storage",
        type=Path,
        default=Path(
            os.environ.get(
                "MEASURE_ANYTHING_STORAGE_DIR",
                os.environ.get(
                    "OAKAGENT_STORAGE_APP", Path(__file__).resolve().parents[2] / "data"
                ),
            )
        )
        / "measure-anything.sqlite3",
        help="Persistent measurement history database",
    )
    args = parser.parse_args(argv)
    if not 0 < args.fps <= 30:
        parser.error("--fps or MEASURE_ANYTHING_FPS must be > 0 and <= 30")

    if args.workers not in range(1, 5):
        parser.error("--workers must be between 1 and 4")
    if args.log_level not in ("DEBUG", "INFO", "WARNING", "ERROR"):
        parser.error("Invalid MEASURE_ANYTHING_LOG_LEVEL")
    return args


def main():
    standalone = bool(os.environ.get("OAKAPP_STATIC_FRONTEND_PORT"))
    args = parse_args(standalone)
    logging.basicConfig(
        level=args.log_level,
        stream=sys.stdout,
        force=True,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
    )
    logger.info("Streaming detector workers: %d", args.workers)

    stopped = threading.Event()
    signal.signal(signal.SIGINT, lambda *_: stopped.set())
    signal.signal(signal.SIGTERM, lambda *_: stopped.set())
    remote = dai.RemoteConnection(serveFrontend=False)
    topics = []
    with serve_frontend(
        args.frontend_dir or Path(__file__).resolve().parents[2] / "frontend" / "dist",
        enabled=not args.no_frontend and not standalone,
    ):
        device = (
            dai.Device(dai.DeviceInfo(args.device)) if args.device else dai.Device()
        )
        if device.getPlatform() != dai.Platform.RVC4:
            device.close()
            raise RuntimeError("This example requires an OAK4.")

        with device, dai.Pipeline(device) as pipeline:
            try:
                if device.getIrDrivers():
                    if device.setIrLaserDotProjectorIntensity(1.0):
                        logger.info(
                            "IR laser dot projector enabled at full intensity (1.0)."
                        )
                    else:
                        logger.warning("Failed to enable IR laser dot projector.")
                else:
                    logger.info("No IR driver detected; skipping the dot projector.")
                store = MeasurementStore(args.storage)
                controller = init_pipeline(
                    pipeline,
                    fps=args.fps,
                    evidence=args.evidence,
                    store=store,
                    workers=args.workers,
                )
                for name, output in (
                    ("Color stream", controller.encoded_video),
                    ("Object annotations", controller.annotations),
                ):
                    remote.addTopic(name, output, "preview")
                    topics.append(name)
                for name, handler in (
                    ("getMeasurementState", controller.get_state),
                    ("calibrateSupportPlane", controller.calibrate),
                    ("selectSupportPlane", controller.select),
                    ("getSupportPlanePreview", controller.preview),
                    ("getMeasurements", controller.get_measurements),
                    ("getMeasurement", controller.get_measurement),
                    ("getMeasurementPreview", controller.get_measurement_preview),
                    ("requestMeasurementUpdate", controller.update_measurement),
                    ("setPreviewOptions", controller.set_preview_options),
                ):
                    remote.registerService(name, handler)

                pipeline.start()
                logger.info("Pipeline started.")
                remote.registerPipeline(pipeline)
                logger.info(
                    "%s",
                    json.dumps(
                        {"capture_profile": controller.get_state({})["capture"]}
                    ),
                )

                while pipeline.isRunning() and not stopped.is_set():
                    pipeline.processTasks()
                    if remote.waitKey(50) == ord("q"):
                        break
            finally:
                if pipeline.isRunning():
                    pipeline.stop()
                    pipeline.wait()
                for name in topics:
                    remote.removeTopic(name)


if __name__ == "__main__":
    main()
