"""Bounded ordered two-output ledger; credits survive calibration retirement."""

import time
from collections import Counter, OrderedDict
from dataclasses import dataclass, field


@dataclass
class Admission:
    frame: object
    plane: object
    sources: tuple
    started: float = field(default_factory=time.monotonic)
    retired: bool = False
    halves: dict = field(default_factory=dict)


class Ledger:
    def __init__(self, budget):
        self.budget = budget
        self.records = OrderedDict()
        self.last_admitted = -1
        self.counts = Counter()

    def admit(self, frame, plane, sources):
        if len(self.records) >= self.budget or frame.sequence <= self.last_admitted:
            raise RuntimeError("Admission credit or source order violation")
        self.records[frame.sequence] = Admission(frame, plane, sources)
        self.last_admitted = frame.sequence
        self.counts["admitted"] += 1

    def retire(self):
        for record in self.records.values():
            record.retired = True

    def accept(self, kind, batch):
        sequence = batch.getSequenceNum()
        record = self.records.get(sequence)
        if record is None or kind in record.halves:
            raise RuntimeError("Unknown, stale or duplicate result half")
        sources = tuple(
            (s.stream, s.sequence_num, s.timestamp, s.timestamp_device)
            for s in batch.sources
        )
        absent_allowed = batch.outcome.value == "failed" and batch.failure_code in (
            "invalid_point_cloud",
            "invalid_source_image",
            "plane_through_reference_origin",
        )
        expected = record.sources[0]
        if (
            sources != record.sources
            or batch.getSequenceNum() != expected[1]
            or batch.getTimestamp() != expected[2]
            or batch.getTimestampDevice() != expected[3]
            or (batch.plane is None and not absent_allowed)
            or (batch.plane is not None and batch.plane != record.plane)
        ):
            raise RuntimeError("Result source timestamps or canonical plane mismatch")
        other = next(iter(record.halves.values()), None)
        if other is not None:
            if (
                other.frame != batch.frame
                or other.plane != batch.plane
                or other.algorithm_id != batch.algorithm_id
            ):
                raise RuntimeError("Joined output identity mismatch")
            detection = batch if kind == "detections" else other
            measurement = batch if kind == "measurements" else other
            same_outcome = (
                detection.outcome == measurement.outcome
                and detection.failure_code == measurement.failure_code
            )
            fit_failed = (
                detection.outcome.value == "success"
                and measurement.outcome.value == "failed"
                and measurement.failure_code == "measurement_failed"
            )
            if not (same_outcome or fit_failed):
                raise RuntimeError("Joined output outcome mismatch")
        record.halves[kind] = batch

    def drain(self):
        while self.records:
            sequence, record = next(iter(self.records.items()))
            if len(record.halves) != 2:
                break
            del self.records[sequence]
            self.counts["retired" if record.retired else "joined"] += 1
            yield sequence, record
