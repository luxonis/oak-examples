import json
import logging
import sqlite3
import threading
import time
from collections import OrderedDict, deque
from copy import deepcopy
from datetime import timedelta
from pathlib import Path
from typing import Any, cast

import cv2
import depthai as dai
import numpy as np
from depthai_nodes.message import (
    MeasureAnythingDetectorConfig,
    MeasureAnythingDetections,
    MeasureAnythingMeasurements,
    SupportPlane,
    SupportPlaneCalibrationControl,
)
from measurement.domain import CalibrationPhase, CalibrationSession, ObjectTracker
from measurement.history import SaveScheduler
from measurement.snapshot import measurement_snapshot
from measurement.storage_node import SaveMessage

from depthai_pipeline.admission import Ledger
from depthai_pipeline.benchmarks import BenchmarkWindow
from depthai_pipeline.geometry import transformed_imu
from depthai_pipeline.preview import PreviewRequest
from depthai_pipeline.rendering import (
    annotated_image,
    candidate_preview,
    gather_points,
    metadata_record,
    native_annotations,
    object_boxes,
    point_cloud_from_array,
    point_validity_masks,
    read_scene,
)

logger = logging.getLogger(__name__)


class Command(dai.Buffer):
    def __init__(self, action, payload):
        super().__init__()
        self.action, self.payload = action, payload


class MeasurementController(dai.node.ThreadedHostNode):
    encoded_video: dai.Node.Output
    annotations: dai.Node.Output

    def __init__(self, profile, evidence=None, store=None, workers=1):
        super().__init__()
        self.budget = 2 if workers == 1 else workers + 2
        self.ledger = Ledger(self.budget)
        self.pending_scene = None
        self.config_delivery = None
        self.detector_config_input: Any = None
        self.profile = profile
        self.store = store
        self._cached_summaries = list(store.list_summaries()) if store else []
        self._state_dirty = True
        self.evidence = Path(evidence) if evidence else None
        if self.evidence:
            self.evidence.mkdir(parents=True, exist_ok=True)
        self.events = {
            name: self.createInput(
                name,
                blocking=name in ("commands", "detections", "measurements"),
                queueSize=size,
            )
            for name, size in (
                ("commands", 16),
                ("calibration", 4),
                ("verification", 2),
                ("imu", 4),
                ("detections", max(4, self.budget)),
                ("measurements", max(4, self.budget)),
                ("saved", 2),
                ("scene", 2),
            )
        }
        self._commands = self.events["commands"].createInputQueue(
            maxSize=16, blocking=True
        )
        self.detector_streams = {
            name: self.createOutput(name)
            for name in ("cloud", "color", "left", "right")
        }
        self.imu = self.createOutput("calibrated_imu")
        self.calibration_cloud = self.createOutput("organized_calibration_cloud")
        self.control = self.createOutput("calibration_control")
        self.config = self.createOutput("detector_config")
        self.history_jobs = self.createOutput("history_jobs")
        self.preview_jobs = self.createOutput("preview_jobs")
        self.session, self.tracker = CalibrationSession(), ObjectTracker()
        self.scheduler = SaveScheduler(
            known_saved=[row["track_id"] for row in self._cached_summaries]
        )
        if store:
            self.tracker.next_id = store.next_track_id
        self.overlays = {"depth": False, "support_plane": False}
        self.visible_tracks = set()
        self.last_measurement_at = None
        self._history_snapshot = {}
        self.candidates = []
        self.previews = {}
        self.frames = OrderedDict()
        self.inflight = self.ledger.records
        self.last_result_sequence = -1
        self.latest_scene = None
        self.last_frame = None
        self.last_error = None
        self.config_dirty = False
        self.verification = None
        self.pending_verification = None
        self.next_verification_at = 0.0
        self.capture_samples = deque(maxlen=60)
        self.measurement_samples = deque(maxlen=30)
        self.rates = {"source_fps": None, "measurement_fps": None}
        self.lock = threading.Lock()
        self._snapshot = {}
        self._benchmarks = {}
        self._preview_snapshot = {}
        self._started_at = None
        self._publish_state()

    def _publish_state(self):
        state = {
            "calibration": {
                "phase": self.session.phase.value,
                "generation": self.session.generation,
                "message": self.session.message,
                "selected": self.session.selected,
                "plane": self.session.plane.toJson() if self.session.plane else None,
                "candidates": self.candidates,
                "recalibration_required": self.session.recalibration_required,
                "verification": self.verification,
            },
            "error": self.last_error,
            "frame_sequence": self.last_frame["sequence"] if self.last_frame else None,
            "capture": self.profile,
            "rates": self.rates,
            "admission": dict(self.ledger.counts),
            "frame": self.last_frame,
            "overlays": dict(self.overlays),
        }
        visible = self._current_visible()
        active = self._current_active()
        history = {
            "items": [
                dict(
                    row,
                    in_frame=row["track_id"] in visible,
                    track_active=row["track_id"] in active,
                )
                for row in self._cached_summaries
            ]
            if self.store
            else [],
            "saving_track_id": self.scheduler.busy.track_id
            if self.scheduler.busy
            else None,
            "pending_track_ids": list(self.scheduler.pending_updates),
            "storage_error": self.scheduler.error,
        }
        with self.lock:
            self._snapshot = deepcopy(state)
            self._preview_snapshot = dict(self.previews)
            self._history_snapshot = history

    def _current_visible(self):
        if (
            self.session.phase is not CalibrationPhase.READY
            or self.last_measurement_at is None
            or time.monotonic() - self.last_measurement_at
            > self.tracker.max_age_seconds
        ):
            return set()
        return self.visible_tracks

    def _current_active(self):
        self.tracker.expire(time.monotonic())
        if self.session.phase is not CalibrationPhase.READY:
            return set()
        return {
            track_id
            for track_id, track in self.tracker.tracks.items()
            if track.confirmed
        }

    @staticmethod
    def _track_id(payload):
        if (
            not isinstance(payload, dict)
            or isinstance(payload.get("track_id"), bool)
            or not isinstance(payload.get("track_id"), int)
            or payload["track_id"] < 1
        ):
            raise ValueError("track_id must be a positive integer.")
        return payload["track_id"]

    def get_measurements(self, _payload):
        with self.lock:
            return deepcopy(self._history_snapshot)

    def get_measurement(self, payload):
        try:
            track_id = self._track_id(payload)
            if self.store is None:
                raise ValueError("Measurement storage is unavailable.")
            return {"measurement": self.store.detail(track_id)}
        except (
            KeyError,
            ValueError,
            OSError,
            RuntimeError,
            sqlite3.Error,
        ) as exception:
            return {"error": str(exception)}

    def update_measurement(self, payload):
        try:
            track_id = self._track_id(payload)
        except ValueError as exception:
            return {"error": str(exception)}
        history = self.get_measurements({})
        if not any(
            row["track_id"] == track_id and row["track_active"]
            for row in history["items"]
        ):
            return {"error": "Object not in frame."}
        return self._enqueue("update_measurement", {"track_id": track_id})

    def get_measurement_preview(self, payload):
        try:
            track_id = self._track_id(payload)
            revision = payload.get("revision")
            if (
                isinstance(revision, bool)
                or not isinstance(revision, int)
                or revision < 1
            ):
                raise ValueError("revision must be a positive integer.")
            if self.store is None:
                raise ValueError("Measurement storage is unavailable.")
            return self.store.preview(track_id, revision)
        except (
            KeyError,
            ValueError,
            OSError,
            RuntimeError,
            sqlite3.Error,
        ) as exception:
            return {"error": str(exception)}

    def set_preview_options(self, payload):
        if (
            not isinstance(payload, dict)
            or set(payload) != {"depth", "support_plane"}
            or any(not isinstance(value, bool) for value in payload.values())
        ):
            return {"error": "depth and support_plane must be booleans."}
        return self._enqueue("preview_options", payload)

    def record_benchmark(self, name, stats):
        with self.lock:
            self._benchmarks[name] = stats

    def get_state(self, _payload):
        with self.lock:
            return deepcopy({**self._snapshot, "benchmarks": self._benchmarks})

    def calibrate(self, payload):
        if not isinstance(payload, dict):
            return {"error": "Expected an object."}
        return self._enqueue("calibrate", {})

    def select(self, payload):
        if not isinstance(payload, dict) or any(
            isinstance(payload.get(key), bool) or not isinstance(payload.get(key), int)
            for key in ("generation", "index")
        ):
            return {"error": "generation and index must be integers."}
        return self._enqueue("select", payload)

    def preview(self, payload):
        if not isinstance(payload, dict) or any(
            isinstance(payload.get(key), bool) or not isinstance(payload.get(key), int)
            for key in ("generation", "index")
        ):
            return {"error": "generation and index must be integers."}
        with self.lock:
            key = payload["generation"], payload["index"]
            image = self._preview_snapshot.get(key)
        return {"jpeg": image} if image else {"error": "This preview has expired."}

    def _enqueue(self, action, payload):
        try:
            self._commands.send(Command(action, dict(payload)))
        except RuntimeError as exception:
            return {"error": str(exception)}
        return {"ok": True}

    def _discard_inflight(self):
        self.pending_scene = None
        self.ledger.retire()
        if self.config_delivery is not None:
            # Delivery may already have occurred. Stop rather than leaking an
            # unconsumed config into a newer calibration generation.
            raise RuntimeError(
                "Recalibration superseded an in-transit configuration; restart the app"
            )

    def _command(self, message):
        try:
            if message.action == "calibrate":
                self.session.start()
                self._discard_inflight()
                self.tracker.clear()
                self.visible_tracks.clear()
                self.scheduler.retain_tracks(set())
                self.candidates = []
                self.previews = {}
                self.verification = None
                self.measurement_samples.clear()
                self.rates["measurement_fps"] = None
                self.control.send(SupportPlaneCalibrationControl.reset())
                self.control.send(SupportPlaneCalibrationControl.start())
            elif message.action == "select":
                self.session.select(
                    message.payload["generation"], message.payload["index"]
                )
                self.config_dirty = True
                self.verification = None
                self.next_verification_at = time.monotonic() + 5
                if self.evidence:
                    self.session.plane.toJsonFile(self.evidence / "support-plane.json")
            elif message.action == "preview_options":
                self.overlays = dict(message.payload)
                if self.overlays["support_plane"]:
                    self.overlays["depth"] = False
                    self.overlays["support_plane"] = self.session.plane is not None
            elif message.action == "update_measurement":
                track_id = message.payload["track_id"]
                if track_id in self._current_active():
                    self.scheduler.request_update(track_id, self.latest_scene.sequence)
            self.last_error = None
        except ValueError as exception:
            self.last_error = str(exception)

    def _scene(self, group):
        frame = read_scene(group, self.session.generation)
        if (
            self.latest_scene is not None
            and frame.sequence <= self.latest_scene.sequence
        ):
            self.ledger.counts["pre_admission_stale"] += 1
            return
        first = self.latest_scene is None
        self.latest_scene = frame
        now = time.monotonic()
        if (
            self.session.phase is not CalibrationPhase.READY
            or self.pending_verification is not None
            or now + 0.5 >= self.next_verification_at
        ):
            self.calibration_cloud.send(getattr(frame, "filtered_cloud", frame.cloud))
        self.frames[frame.sequence] = frame
        while len(self.frames) > 24:
            self.frames.popitem(last=False)
        self.capture_samples.append(
            (
                frame.color.getSequenceNum(),
                frame.color.getTimestampDevice().total_seconds(),
            )
        )
        if len(self.capture_samples) > 1:
            elapsed = self.capture_samples[-1][1] - self.capture_samples[0][1]
            if elapsed > 0:
                self.rates["source_fps"] = (
                    self.capture_samples[-1][0] - self.capture_samples[0][0]
                ) / elapsed
        if first and self.evidence:
            (self.evidence / "camera-calibration.json").write_text(
                json.dumps(
                    {
                        "capture_profile": self.profile,
                        "streams": {
                            name: metadata_record(group[name])
                            for name in (
                                "pointCloud",
                                "color",
                                "left",
                                "right",
                                "depth",
                            )
                        },
                    },
                    indent=2,
                )
            )
        if self.session.phase is not CalibrationPhase.READY:
            self._display(
                frame,
                [],
                "Select a calibrated support plane to enable object measurements.",
            )
        else:
            self._offer_scene(frame)

    def _offer_scene(self, frame):
        newest = max(
            self.ledger.last_admitted,
            self.pending_scene.sequence if self.pending_scene is not None else -1,
            self.config_delivery[0].sequence
            if self.config_delivery is not None
            else -1,
        )
        if frame.sequence <= newest:
            self.ledger.counts["pre_admission_stale"] += 1
            return
        if self.pending_scene is not None:
            self.ledger.counts["pre_admission_replaced"] += 1
        self.pending_scene = frame

    @staticmethod
    def _canonical_plane(plane):
        if plane.offset_mm < 0:
            return SupportPlane(
                normal=tuple(-v for v in plane.normal), offset_mm=-plane.offset_mm
            )
        return plane

    def _advance_admission(self):
        now = time.monotonic()
        if self.config_delivery is not None:
            frame, plane, generation, started = self.config_delivery
            if generation != self.session.generation:
                raise RuntimeError(
                    "Configuration delivery generation changed; restart the app"
                )
            size = self.detector_config_input.getSize()
            if size == 1:
                self.config_delivery = None
                self.config_dirty = False
                self._submit(frame, plane)
            elif size != 0 or now - started > 5:
                raise RuntimeError(
                    "Detector configuration delivery failed; restart the app"
                )
            return
        if (
            self.session.phase is not CalibrationPhase.READY
            or self.pending_scene is None
            or len(self.inflight) >= self.budget
        ):
            return
        # All retired credits must drain before any new-generation admission.
        if any(record.retired for record in self.inflight.values()):
            return
        frame = self.pending_scene
        if frame.sequence <= self.ledger.last_admitted:
            self.ledger.counts["pre_admission_stale"] += 1
            self.pending_scene = None
            return
        plane = self._canonical_plane(self.session.plane)
        if self.config_dirty:
            if self.inflight:
                return
            if self.detector_config_input.getSize() != 0:
                raise RuntimeError(
                    "Detector config queue was not empty at the calibration barrier"
                )
            self.pending_scene = None
            self.config_delivery = frame, plane, self.session.generation, now
            self.config.send(
                MeasureAnythingDetectorConfig(supportPlane=self.session.plane)
            )
        else:
            self.pending_scene = None
            self._submit(frame, plane)

    def _submit(self, frame, plane):
        if hasattr(frame, "valid_points"):
            finite = frame.valid_points
        elif getattr(frame, "valid_mask", None) is not None:
            finite = gather_points(frame.points, frame.valid_mask)
        else:
            _, mask = point_validity_masks(frame.points)
            finite = gather_points(frame.points, mask)
        cloud = point_cloud_from_array(finite, frame.cloud)
        # Row filtering changes the cloud layout. Retain the calibrated depth
        # rectangle independently for the detector's visibility checks.
        cloud.setTransformation(frame.depth.getTransformation())
        # Preview rendering retains frame.color; left and right are only sent here.
        images = [frame.color.clone(), frame.left, frame.right]
        ts = frame.cloud.getTimestampDevice()
        for image in images:
            image.setTimestampDevice(ts)
        messages = (cloud, *images)
        sources = tuple(
            (
                name,
                message.getSequenceNum(),
                message.getTimestamp(),
                message.getTimestampDevice(),
            )
            for name, message in zip(("pointCloud", "color", "left", "right"), messages)
        )
        self.ledger.admit(frame, plane, sources)
        for name, message in zip(("cloud", "color", "left", "right"), messages):
            self.detector_streams[name].send(message)

    def _imu(self, message):
        if self.latest_scene is not None:
            color_pose = np.linalg.inv(self.latest_scene.projection.reference_to_camera)
            self.imu.send(transformed_imu(message, color_pose[:3, :3]))

    def _calibration(self, result):
        if self.session.phase is not CalibrationPhase.CALIBRATING:
            return
        self.session.finish(result.candidates)
        reference = self.frames.get(result.getSequenceNum()) or self.latest_scene
        best = max(
            (candidate.inlier_count for candidate in result.candidates), default=0
        )
        self.candidates = [
            {
                "index": index,
                "plane": candidate.plane.toJson(),
                "inlier_count": candidate.inlier_count,
                "inlier_ratio": candidate.inlier_ratio,
                "recommended": candidate.inlier_count == best,
            }
            for index, candidate in enumerate(result.candidates)
        ]
        self.previews = {
            (self.session.generation, index): candidate_preview(
                reference, candidate.plane
            )
            for index, candidate in enumerate(result.candidates)
            if reference is not None
        }
        logger.info(
            "%s",
            json.dumps(
                {"calibration": self.session.phase.value, "candidates": self.candidates}
            ),
        )

    def _detections(self, batch):
        self.ledger.accept("detections", batch)
        self._complete()

    def _verify_due(self, now):
        if (
            self.session.phase is CalibrationPhase.READY
            and self.latest_scene is not None
            and self.pending_verification is None
            and now >= self.next_verification_at
        ):
            self.pending_verification = (
                self.session.generation,
                self.session.plane,
                self.latest_scene.sequence,
            )
            self.next_verification_at = now + 5
            self.control.send(SupportPlaneCalibrationControl.verify(self.session.plane))

    def _verification(self, result):
        pending = self.pending_verification
        if pending is None:
            return
        self.pending_verification = None
        generation, plane, minimum_sequence = pending
        if (
            generation != self.session.generation
            or self.session.phase is not CalibrationPhase.READY
            or self.session.plane.toJson() != plane.toJson()
            or result.plane.toJson() != plane.toJson()
        ):
            return
        if result.getSequenceNum() < minimum_sequence:
            self.next_verification_at = 0
            return
        self.verification = {
            "accepted": result.accepted,
            "gravity_angle_deg": result.gravity_angle_deg,
            "on_plane_ratio": result.on_plane_ratio,
            "sequence": result.getSequenceNum(),
        }
        logger.debug(
            "%s", json.dumps({"support_plane_verification": self.verification})
        )
        if result.accepted:
            return
        logger.warning(
            "Support plane verification failed. Measurements paused; recalibrate."
        )
        self.session.invalidate(
            "The support plane no longer matches the scene or gravity. "
            "Measurements are paused. Keep the camera fixed and recalibrate the support surface."
        )
        self._discard_inflight()
        self.tracker.clear()
        self.visible_tracks.clear()
        self.last_measurement_at = None
        self.measurement_samples.clear()
        self.rates["measurement_fps"] = None
        self.scheduler.retain_tracks(set())
        self.candidates = []
        self.previews = {}
        self.last_frame = None
        self.config_dirty = False
        self.overlays["support_plane"] = False

    def _measurements(self, batch):
        self.ledger.accept("measurements", batch)
        self._complete()

    def _complete(self):
        for sequence, record in self.ledger.drain():
            if (
                record.retired
                or record.frame.generation != self.session.generation
                or self.session.phase is not CalibrationPhase.READY
            ):
                continue
            if sequence <= self.last_result_sequence:
                raise RuntimeError("Result sequence regressed")
            self._apply_pair(
                sequence,
                record.halves["detections"],
                record.halves["measurements"],
                record.frame,
            )

    def _apply_pair(self, sequence, detected, measured, reference):
        self.last_result_sequence = sequence
        self.measurement_samples.append(time.monotonic())
        if len(self.measurement_samples) > 1:
            self.rates["measurement_fps"] = (len(self.measurement_samples) - 1) / (
                self.measurement_samples[-1] - self.measurement_samples[0]
            )
        objects = object_boxes(detected, reference.projection)
        by_candidate = {item.candidate_id: item for item in measured.items}
        for detected_object in objects:
            item = by_candidate.get(detected_object["candidate_id"])
            detected_object["status"] = (
                item.status.value if item is not None else "measurement_failed"
            )
            detected_object["dimensions_mm"] = (
                [item.cuboid.length_mm, item.cuboid.width_mm, item.cuboid.height_mm]
                if item is not None and item.cuboid
                else None
            )
        objects = [
            detected_object
            for detected_object in self.tracker.update(objects, time.monotonic())
            if self.tracker.is_confirmed(detected_object["track_id"])
        ]
        self.last_measurement_at = time.monotonic()
        self.visible_tracks = {
            detected_object["track_id"] for detected_object in objects
        }
        self.scheduler.retain_tracks(self._current_active())
        if self.store is not None and self.scheduler.busy is None:
            eligible = {
                detected_object["track_id"]: measurement_snapshot(
                    detected_object,
                    detected,
                    measured,
                    reference,
                    self.profile,
                    self.tracker.next_id,
                )
                for detected_object in objects
                if detected_object["status"] == "measured"
                and self.scheduler.needs_snapshot(detected_object["track_id"])
            }
            request = self.scheduler.choose(sequence, eligible)
            if request is not None:
                self.history_jobs.send(SaveMessage(request))
        failure_code = None
        if measured.outcome is MeasureAnythingMeasurements.Outcome.FAILED:
            failure_code = measured.failure_code
            message = f"Frame failed: {failure_code}. No measurement is available."
        elif objects:
            complete = sum(
                detected_object["status"] == "measured" for detected_object in objects
            )
            message = (
                f"{len(objects)} objects detected, {complete} with complete dimensions."
            )
        else:
            message = "No eligible objects in view. Keep each object fully visible and separated."
        self._display(reference, objects, message, failure_code=failure_code)
        if self.evidence:
            cv2.imwrite(str(self.evidence / "rgb.png"), reference.image)
            cv2.imwrite(
                str(self.evidence / "overlay.png"),
                annotated_image(reference.image, objects),
            )
            (self.evidence / "latest.json").write_text(
                json.dumps(
                    {
                        "state": self._state_data(),
                        "frame": self.last_frame,
                        "outcome": measured.outcome.value,
                        "failure_code": measured.failure_code,
                        "measurement_plane": measured.plane.toJson()
                        if measured.plane is not None
                        else None,
                        "algorithm_id": measured.algorithm_id,
                    },
                    indent=2,
                )
            )

    def _state_data(self):
        self._publish_state()
        return self.get_state({})

    def _saved(self, acknowledgement):
        self.scheduler.complete(acknowledgement.request, acknowledgement.error)
        if self.store is not None:
            self._cached_summaries = list(self.store.list_summaries())

    def _display(self, frame, objects, message, failure_code=None):
        self.last_frame = {
            "sequence": frame.sequence,
            "video_sequence": frame.color.getSequenceNum(),
            "width": frame.color.getWidth(),
            "height": frame.color.getHeight(),
            "objects": objects,
            "message": message,
            "failure_code": failure_code,
        }
        self.preview_jobs.send(
            PreviewRequest(
                frame,
                depth=self.overlays["depth"],
                plane=self.session.plane if self.overlays["support_plane"] else None,
                annotations=native_annotations(frame.color, objects),
            )
        )

    def _watchdog(self):
        self.scheduler.retain_tracks(self._current_active())
        self._verify_due(time.monotonic())
        if self._started_at is None:
            return
        if self.latest_scene is None and time.monotonic() - self._started_at > 30:
            raise RuntimeError(
                "No synchronized RGB, mono, and depth point cloud arrived within 30 seconds."
            )
        if (
            self.inflight
            and time.monotonic() - next(iter(self.inflight.values())).started > 30
        ):
            raise RuntimeError(
                "Object processing did not return a result within 30 seconds."
            )

    def run(self):
        self._started_at = time.monotonic()
        handlers = {
            "commands": self._command,
            "saved": self._saved,
            "calibration": self._calibration,
            "verification": self._verification,
            "imu": self._imu,
            "detections": self._detections,
            "measurements": self._measurements,
            "scene": self._scene,
        }
        try:
            while self.isRunning():
                events = dai.MessageQueue.getAny(
                    self.events, timedelta(milliseconds=20)
                )
                changed = False
                for name, handler in handlers.items():
                    if name in events:
                        handler(events[name])
                        if name != "imu":
                            changed = True
                # A completion and a newer scene can share this batch. Refill
                # once, after the newest scene has replaced any waiting frame.
                self._advance_admission()
                self._watchdog()
                if changed or self._state_dirty:
                    self._publish_state()
                    self._state_dirty = False
        except Exception as exception:
            if self.isRunning():
                self.last_error = str(exception)
                self._publish_state()
                raise


class BenchmarkLogger(dai.node.ThreadedHostNode):
    def __init__(self, record_benchmark):
        super().__init__()
        self.record_benchmark = record_benchmark
        self.events = {
            name: self.createInput(name, queueSize=256)
            for name in (
                "detector_message",
                "dimensioner_message",
                "detector_report",
                "dimensioner_report",
            )
        }

    def run(self):
        windows = {
            name: BenchmarkWindow(time.monotonic())
            for name in ("MeasureAnythingDetector", "MeasureAnythingDimensioner")
        }
        while self.isRunning():
            remaining = max(
                0,
                min(
                    window.started_at + window.interval_seconds
                    for window in windows.values()
                )
                - time.monotonic(),
            )
            events = dai.MessageQueue.getAny(self.events, timedelta(seconds=remaining))
            for prefix, name in (
                ("detector", "MeasureAnythingDetector"),
                ("dimensioner", "MeasureAnythingDimensioner"),
            ):
                message = cast(
                    MeasureAnythingDetections | MeasureAnythingMeasurements | None,
                    events.get(prefix + "_message"),
                )
                if message is not None:
                    windows[name].record_message(
                        failed=message.outcome.value == "failed"
                    )
                report = cast(
                    dai.BenchmarkReport | None, events.get(prefix + "_report")
                )
                if report is not None:
                    windows[name].add_report(
                        int(report.numMessagesReceived), report.averageLatency
                    )
                stats = windows[name].report(time.monotonic())
                if stats is not None:
                    self.record_benchmark(name, stats)
                    logger.debug(
                        "%s", json.dumps({"measurement_benchmark": name, **stats})
                    )
