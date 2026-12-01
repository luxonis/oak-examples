import argparse
import json
import logging
import os
from pathlib import Path
import signal
import threading

import depthai as dai
from depthai_nodes.runtime import serve_frontend

from measurement.history import MeasurementStore
from depthai_pipeline.init_pipeline import DEFAULT_FPS, init_pipeline


logger = logging.getLogger(__name__)


def main():
    standalone = bool(os.environ.get("OAKAPP_STATIC_FRONTEND_PORT"))
    parser = argparse.ArgumentParser(description="Measure anything with an OAK4.")
    parser.add_argument(
        "--log-level", choices=("DEBUG", "INFO", "WARNING", "ERROR"), default="INFO"
    )
    parser.add_argument(
        "--fps",
        type=float,
        default=DEFAULT_FPS if standalone else 2,
        help="Capture rate (default: 2 peripheral, 10 standalone).",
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
                "OAKAGENT_STORAGE_APP",
                Path(__file__).resolve().parents[2] / "data",
            )
        )
        / "measure-anything.sqlite3",
        help="Persistent measurement history database",
    )
    args = parser.parse_args()
    logging.basicConfig(
        level=args.log_level,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
    )
    if not 0 < args.fps <= 30:
        parser.error("--fps must be greater than zero and at most 30")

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
                    pipeline, fps=args.fps, evidence=args.evidence, store=store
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
