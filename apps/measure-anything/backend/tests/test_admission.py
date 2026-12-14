"""Ordered credits, calibration retirement and paused-producer integration checks."""

import sys
from datetime import timedelta
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import depthai as dai
import pytest
from depthai_nodes.message import (
    MeasureAnythingDetections,
    MeasureAnythingMeasurements,
    SupportPlane,
)
from depthai_nodes.message.measure_anything import _MeasureAnythingSourceTiming

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from depthai_pipeline.admission import Ledger
from depthai_pipeline.nodes import MeasurementController
from measurement.domain import CalibrationPhase, ObjectTracker

PLANE = SupportPlane(normal=(0, 0, -1), offset_mm=1000)


def frame(sequence, generation=1):
    return SimpleNamespace(sequence=sequence, generation=generation)


def sources(sequence):
    return tuple(
        (
            name,
            sequence + i,
            timedelta(seconds=sequence + i),
            timedelta(seconds=sequence + 10),
        )
        for i, name in enumerate(("pointCloud", "color", "left", "right"))
    )


def batch(sequence, kind="detections", plane=PLANE):
    cls = (
        MeasureAnythingDetections
        if kind == "detections"
        else MeasureAnythingMeasurements
    )
    return cls(
        frame="synthetic/CAM_A",
        plane=plane,
        sources=tuple(
            _MeasureAnythingSourceTiming(
                stream=n, sequence_num=s, timestamp=t, timestamp_device=d
            )
            for n, s, t, d in sources(sequence)
        ),
        algorithm_id="test",
    )


def test_ledger_both_arrival_orders_gaps_full_credit_and_unknowns():
    ledger = Ledger(2)
    ledger.admit(frame(1), PLANE, sources(1))
    ledger.admit(frame(7), PLANE, sources(7))
    with pytest.raises(RuntimeError):
        ledger.admit(frame(8), PLANE, sources(8))
    for kind in ("measurements", "detections"):
        ledger.accept(kind, batch(7, kind))
    assert list(ledger.drain()) == []
    ledger.accept("detections", batch(1))
    with pytest.raises(RuntimeError):
        ledger.accept("detections", batch(1))
    with pytest.raises(RuntimeError):
        ledger.accept("measurements", batch(8, "measurements"))
    ledger.accept("measurements", batch(1, "measurements"))
    assert [s for s, _ in ledger.drain()] == [1, 7]
    with pytest.raises(RuntimeError):
        ledger.accept("measurements", batch(7, "measurements"))


def test_wrong_plane_and_timestamp_never_enter_pending():
    ledger = Ledger(2)
    ledger.admit(frame(1), PLANE, sources(1))
    with pytest.raises(RuntimeError):
        ledger.accept(
            "detections",
            batch(1, plane=SupportPlane(normal=(0, 0, -1), offset_mm=1200)),
        )
    wrong = batch(1)
    wrong.setTimestampDevice(timedelta(seconds=555))
    with pytest.raises(RuntimeError):
        ledger.accept("detections", wrong)
    assert ledger.records[1].halves == {}


def test_retirement_keeps_half_joined_credit_and_never_updates_tracking():
    with dai.Pipeline(False) as p:
        controller = p.create(MeasurementController, profile={}, workers=3)
        controller.session.generation = 1
        controller.session.phase = CalibrationPhase.READY
        controller.session.plane = PLANE
        for sequence in (1, 2, 3):
            controller.ledger.admit(frame(sequence), PLANE, sources(sequence))
        controller._detections(batch(1))
        controller._apply_pair = Mock()
        controller._discard_inflight()
        assert len(controller.inflight) == 3
        controller.session.generation = 2
        for sequence in (3, 2, 1):
            if sequence != 1:
                controller._detections(batch(sequence))
            controller._measurements(batch(sequence, "measurements"))
        assert not controller.inflight
        controller._apply_pair.assert_not_called()
        assert controller.ledger.counts["retired"] == 3


def test_delivery_observation_paused_pending_and_supersession():
    with dai.Pipeline(False) as p:
        c = p.create(MeasurementController, profile={}, workers=2)
        c.session.generation = 1
        c.session.phase = CalibrationPhase.READY
        c.session.plane = PLANE
        c.detector_config_input = Mock()
        c.detector_config_input.getSize.return_value = 0
        c.config_dirty = True
        c.pending_scene = frame(5)
        c._submit = Mock()
        c._advance_admission()
        assert c.config_delivery is not None
        c._advance_admission()
        c._submit.assert_not_called()
        c.detector_config_input.getSize.return_value = 1
        c._advance_admission()
        c._submit.assert_called_once()
        c.pending_scene = frame(9)
        c._advance_admission()
        assert c._submit.call_args.args[0].sequence == 9
        c.config_delivery = (frame(10), PLANE, 1, 0)
        with pytest.raises(RuntimeError):
            c._discard_inflight()
        c.detector_config_input.getSize.return_value = 0
        with pytest.raises(RuntimeError, match="delivery failed"):
            c._advance_admission()


def test_ten_observations_and_two_second_expiry():
    tracker = ObjectTracker()
    obj = {"bbox": (0, 0, 20, 20), "center_mm": (0, 0, 800)}
    for i in range(9):
        row = tracker.update([dict(obj)], i * 0.1)[0]
        assert not tracker.is_confirmed(row["track_id"])
    row = tracker.update([dict(obj)], 0.9)[0]
    assert tracker.is_confirmed(row["track_id"])
    tracker.expire(2.91)
    assert not tracker.tracks


def test_actual_streaming_config_barrier_and_retired_half_join():
    import time

    import numpy as np
    from depthai_nodes.node import MeasureAnythingDetector, MeasureAnythingDimensioner

    def native_frame(sequence, generation):
        def stamp(message):
            message.setSequenceNum(sequence)
            message.setTimestamp(timedelta(seconds=sequence))
            message.setTimestampDevice(timedelta(seconds=sequence + 10))
            return message

        pose = dai.Extrinsics(
            np.eye(4).tolist(), dai.CameraBoardSocket.CAM_A, dai.LengthUnit.MILLIMETER
        )
        pose.toDeviceId = "synthetic"
        meta = dai.ImgTransformation(
            32,
            24,
            [[100, 0, 15.5], [0, 100, 11.5], [0, 0, 1]],
            dai.CameraModel.Perspective,
            [],
            pose,
        )
        cloud = stamp(dai.PointCloudData())
        points = np.array([[1, 2, 900], [3, 4, 901], [5, 6, 902]], np.float32)
        cloud.setPoints(points)
        cloud.setTransformation(meta)
        images = []
        for index in range(3):
            img = stamp(dai.ImgFrame())
            img.setType(
                dai.ImgFrame.Type.BGR888i if index == 0 else dai.ImgFrame.Type.GRAY8
            )
            img.setFrame(np.full((24, 32, 3) if index == 0 else (24, 32), 35, np.uint8))
            img.setWidth(32)
            img.setHeight(24)
            img.setTransformation(meta)
            images.append(img)
        return SimpleNamespace(
            sequence=sequence,
            generation=generation,
            points=points,
            cloud=cloud,
            depth=images[1],
            color=images[0],
            left=images[1],
            right=images[2],
        )

    with dai.Pipeline(False) as p:
        c = p.create(MeasurementController, profile={}, workers=3)
        c.run = lambda: None
        detector = p.create(MeasureAnythingDetector).build(
            *(c.detector_streams[n] for n in ("cloud", "color", "left", "right")),
            numWorkers=3,
        )
        detector.inputConfig.setMaxSize(1)
        c.detector_config_input = detector.inputConfig
        c.config.link(detector.inputConfig)
        dimensioner = p.create(MeasureAnythingDimensioner).build(detector.out)
        dq = detector.out.createOutputQueue(maxSize=4, blocking=True)
        mq = dimensioner.out.createOutputQueue(maxSize=4, blocking=True)
        c._apply_pair = Mock()
        p.start()
        try:
            for generation in (1, 2, 3):
                c.session.generation = generation
                c.session.phase = CalibrationPhase.READY
                c.session.plane = SupportPlane(
                    normal=(0, 0, -1), offset_mm=1000 + generation
                )
                c.config_dirty = True
                c.pending_scene = native_frame(generation, generation)
                c._advance_admission()
                deadline = __import__("time").monotonic() + 8
                while not c.inflight:
                    assert time.monotonic() < deadline
                    c._advance_admission()
                    time.sleep(0.001)
                result = dq.get(timedelta(seconds=10))
                fit = mq.get(timedelta(seconds=5))
                assert result.plane == c.session.plane
                c._detections(result)
                c._discard_inflight()
                c.session.generation += 1
                c._measurements(fit)
                assert not c.inflight
            c._apply_pair.assert_not_called()
            assert c.ledger.counts["retired"] == 3
        finally:
            p.stop()


def test_newest_pending_group_survives_stale_capture_and_drains_without_more_input():
    with dai.Pipeline(False) as p:
        c = p.create(MeasurementController, profile={}, workers=2)
        c.session.generation = 1
        c.session.phase = CalibrationPhase.READY
        c.session.plane = PLANE
        c._apply_pair = Mock()
        c._submit = Mock()
        for sequence in (1, 2):
            c.ledger.admit(frame(sequence), PLANE, sources(sequence))
        for sequence in (7, 8, 8, 6, 9):
            c._offer_scene(frame(sequence))
        assert c.pending_scene.sequence == 9
        assert c.ledger.counts["pre_admission_replaced"] == 2
        assert c.ledger.counts["pre_admission_stale"] == 2
        c._advance_admission()
        c._submit.assert_not_called()
        for sequence in (1, 2):
            c._detections(batch(sequence))
            c._measurements(batch(sequence, "measurements"))
        c._submit.assert_called_once()
        assert c._submit.call_args.args[0].sequence == 9
        assert c.pending_scene is None
        c.config_delivery = (frame(20), PLANE, 1, 0)
        c._offer_scene(frame(19))
        assert c.pending_scene is None


def test_completed_pairs_and_benchmark_rates(monkeypatch):
    from depthai_pipeline import nodes
    from depthai_pipeline.benchmarks import BenchmarkWindow

    with dai.Pipeline(False) as p:
        c = p.create(MeasurementController, profile={}, workers=3)
        c.session.generation = 1
        c.session.phase = CalibrationPhase.READY
        c.session.plane = PLANE
        c._display = Mock()
        clock = SimpleNamespace(monotonic=Mock(return_value=10.0))
        monkeypatch.setattr(nodes, "time", clock)
        for sequence in (1, 21):
            source = frame(sequence)
            source.projection = None
            c.ledger.admit(source, PLANE, sources(sequence))
            c._detections(batch(sequence))
            assert c.rates["measurement_fps"] is None
            clock.monotonic.return_value += 0.5
            c._measurements(batch(sequence, "measurements"))
        assert c.rates == {"source_fps": None, "measurement_fps": 2.0}
        assert c.ledger.counts["joined"] == 2

    window = BenchmarkWindow(0)
    window.record_message()
    window.record_message(failed=True)
    window.add_report(3, 0.1)
    window.add_report(1, 0.3)
    assert window.report(9) is None
    stats = window.report(10)
    assert stats["fps"] == 0.2
    assert stats["failed_messages"] == 1
    assert stats["source_to_output_latency_ms"] == pytest.approx(150)
    assert window.report(20)["fps"] == 0
