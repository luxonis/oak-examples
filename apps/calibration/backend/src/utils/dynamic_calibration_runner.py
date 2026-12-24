"""Drive one DynamicCalibration node through a quality check or a recalibration.

The runner is polled from the main loop and never blocks it. A run loads images
until the node reports full data and coverage, then asks the node to solve.
Loaded images are kept when a run stops for lack of coverage, so a forced run
can solve with them. A normal run starts from no images, because a full image
set that lacks coverage cannot gain any.
"""

import logging
import time
from dataclasses import dataclass, field
from typing import Callable, Optional, TypeVar

import depthai as dai

logger = logging.getLogger(__name__)

LOAD_INTERVAL_S = 0.5
COVERAGE_TIMEOUT_S = 30.0
RESPONSE_TIMEOUT_S = 30.0
INVALID_TRANSLATION_INFO = "A multisensor pairwise recalibration changed the translation direction by 15 degrees or more"

Commands = dai.DynamicCalibrationControl.Commands
Message = TypeVar("Message", dai.CoverageData, dai.DynamicCalibrationResult)


@dataclass
class Progress:
    data_acquired: float = 0.0
    coverage_acquired: float = 0.0


@dataclass
class Run:
    kind: str  # "quality" or "recalibration"
    force: bool
    started_at: float
    phase: str = "collecting"  # "collecting" or "solving"
    progress: Progress = field(default_factory=Progress)
    request_sent_at: Optional[float] = None
    last_coverage_at: Optional[float] = None
    # When data or coverage last grew. A run stops only after 30 seconds without
    # growth: an unsynchronized FFC rig gains data slowly but steadily.
    last_progress_at: float = 0.0


@dataclass(frozen=True)
class RunFailure:
    code: str  # "insufficient_coverage", "timed_out", "rejected" or "failed"
    message: str
    can_force: bool


@dataclass(frozen=True)
class RunResult:
    kind: str
    calibration: dai.CalibrationHandler
    difference: dai.CalibrationQualityData


class DynamicCalibrationRunner:
    def __init__(
        self,
        node: dai.node.DynamicCalibration,
        keep_camera_centers: bool,
        relaxed_coverage: bool,
        on_coverage: Callable[[Optional[dai.CoverageData]], None],
    ) -> None:
        self._control = node.inputControl.createInputQueue()
        self._coverage = node.coverageOutput.createOutputQueue(
            maxSize=4, blocking=False
        )
        self._results = node.calibrationOutput.createOutputQueue(
            maxSize=4, blocking=False
        )
        self._keep_camera_centers = keep_camera_centers
        self._relaxed_coverage = relaxed_coverage
        self._on_coverage = on_coverage
        self._configured = False
        self.run: Optional[Run] = None

    def start(self, kind: str, force: bool):
        if not self._configured:
            self._configure()
        if not force:
            self._reset()
        now = time.monotonic()
        self.run = Run(kind=kind, force=force, started_at=now, last_progress_at=now)

    def cancel(self):
        self.run = None
        self._reset()

    def apply(self, calibration: dai.CalibrationHandler):
        """Use `calibration` in the running pipeline without flashing it."""
        self._send(
            dai.DynamicCalibrationControl(Commands.ApplyCalibration(calibration))
        )
        self._reset()

    def poll(self):
        """Advance the current run. Returns a RunResult or RunFailure when the run ends."""
        if self.run is None:
            return None
        now = time.monotonic()
        try:
            if self.run.phase == "collecting":
                return self._poll_coverage(self.run, now)
            return self._poll_result(self.run, now)
        except _RunEnded as ended:
            self.run = None
            self._on_coverage(None)
            if not _keeps_images(ended.outcome):
                self._reset()
            return ended.outcome

    def _configure(self):
        if self._relaxed_coverage:
            self._send(
                dai.DynamicCalibrationControl.setPerformanceMode(
                    dai.DynamicCalibrationControl.PerformanceMode.RELAXED_COVERAGE
                )
            )
        self._configured = True

    def _poll_coverage(self, run: Run, now: float):
        coverage = self._latest(self._coverage, dai.CoverageData)
        if coverage is not None:
            run.request_sent_at = None
            run.last_coverage_at = now
            progress = Progress(coverage.dataAcquired, coverage.coverageAcquired)
            if (
                progress.data_acquired > run.progress.data_acquired
                or progress.coverage_acquired > run.progress.coverage_acquired
            ):
                run.last_progress_at = now
            run.progress = progress
            self._on_coverage(coverage)
            self._evaluate_coverage(run, now)
            if run.phase == "solving":
                return None
        if run.request_sent_at is None:
            if (
                run.last_coverage_at is not None
                and now - run.last_coverage_at < LOAD_INTERVAL_S
            ):
                return None
            self._send(dai.DynamicCalibrationControl(Commands.LoadImage()))
            run.request_sent_at = now
        elif now - run.request_sent_at > RESPONSE_TIMEOUT_S:
            raise _RunEnded(
                RunFailure(
                    "failed", "Dynamic Calibration did not respond. Try again.", False
                )
            )
        return None

    def _evaluate_coverage(self, run: Run, now: float):
        progress = run.progress
        if run.force or (
            progress.data_acquired >= 100 and progress.coverage_acquired >= 100
        ):
            self._on_coverage(None)
            self._send(
                dai.DynamicCalibrationControl.calibrate(
                    run.force, keepCameraCenters=self._keep_camera_centers
                )
            )
            run.phase = "solving"
            run.request_sent_at = now
            return
        if progress.data_acquired >= 100:
            raise _RunEnded(
                RunFailure(
                    "insufficient_coverage",
                    f"The scene covered only {progress.coverage_acquired:.0f}% of the image area.",
                    True,
                )
            )
        if now - run.last_progress_at > COVERAGE_TIMEOUT_S:
            raise _RunEnded(
                RunFailure(
                    "timed_out",
                    f"No new image features were found for {COVERAGE_TIMEOUT_S:.0f} seconds"
                    f" ({progress.data_acquired:.0f}% of the images,"
                    f" {progress.coverage_acquired:.0f}% coverage).",
                    True,
                )
            )

    def _poll_result(self, run: Run, now: float):
        message = self._latest(self._results, dai.DynamicCalibrationResult)
        if message is None:
            if now - (run.request_sent_at or now) > RESPONSE_TIMEOUT_S:
                raise _RunEnded(
                    RunFailure(
                        "failed",
                        "Dynamic Calibration did not return a result. Try again.",
                        False,
                    )
                )
            return None
        if message.calibrationData is None:
            logger.info("Dynamic Calibration returned no result: %s", message.info)
            if message.info == INVALID_TRANSLATION_INFO:
                raise _RunEnded(RunFailure("rejected", message.info, False))
            raise _RunEnded(
                RunFailure(
                    "failed", message.info or "Dynamic Calibration failed.", True
                )
            )
        data = message.calibrationData
        raise _RunEnded(
            RunResult(run.kind, data.newCalibration, data.calibrationDifference)
        )

    def _reset(self):
        self._on_coverage(None)
        self._send(dai.DynamicCalibrationControl(Commands.ResetData()))
        self._coverage.tryGetAll()
        self._results.tryGetAll()

    def _send(self, command: dai.DynamicCalibrationControl):
        self._control.send(command)

    @staticmethod
    def _latest(queue: dai.MessageQueue, kind: type[Message]) -> Optional[Message]:
        """The newest message in `queue`, dropping older ones; None when it is empty."""
        messages = queue.tryGetAll()
        if not messages:
            return None
        message = messages[-1]
        if not isinstance(message, kind):
            raise TypeError(f"Expected {kind.__name__}, got {type(message).__name__}.")
        return message


def _keeps_images(outcome: "RunResult | RunFailure"):
    return isinstance(outcome, RunFailure) and outcome.code in (
        "insufficient_coverage",
        "timed_out",
    )


class _RunEnded(Exception):
    def __init__(self, outcome: "RunResult | RunFailure") -> None:
        super().__init__()
        self.outcome = outcome
