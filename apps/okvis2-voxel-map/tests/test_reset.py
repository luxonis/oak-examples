"""Offline tests of the SLAM reset: the watchdog, the restart of the SLAM process and the clearing of the map.

Run from the example directory: python -m unittest discover -s tests -t .
They need numpy only (no device, no depthai). A small Python script stands in for okvis_live.
"""

import struct
import sys
import tempfile
import time
import unittest
from pathlib import Path

import numpy as np

from utils.mapper import Mapper
from utils.objects import MIN_SIGHTINGS, ObjectMap
from utils.reset import SlamResetter, segment_path
from utils.slam import (
    KEYFRAME,
    LOST,
    POSE,
    RECOGNISED_PLACE,
    OkvisRunner,
    SlamWatchdog,
    read_records,
)

GOOD, MARGINAL = 0, 1


def pose_record(pose_id, t_ns, p, quality=GOOD, flags=0):
    return b"P" + POSE.pack(pose_id, t_ns, *p, *np.eye(3).ravel(), quality, flags)


class WatchdogTests(unittest.TestCase):
    def feed(self, w, t, p, quality=GOOD, flags=0):
        w.on_pose(int(t * 1e9), np.asarray(p, float), quality, flags, t)

    def test_lost_resets_after_the_set_time_only(self):
        w = SlamWatchdog(3.0)
        self.feed(w, 1.0, [0, 0, 0])
        for t in np.arange(1.1, 4.0, 0.1):
            self.feed(w, t, [0, 0, 0], LOST)
            self.assertIsNone(w.reason(t))
        self.feed(w, 4.2, [0, 0, 0], LOST)
        self.assertIn("lost", w.reason(4.2))

    def test_tracking_again_restarts_the_clock(self):
        w = SlamWatchdog(3.0)
        self.feed(w, 1.0, [0, 0, 0])
        self.feed(w, 2.0, [0, 0, 0], LOST)
        self.feed(w, 4.0, [0, 0, 0], MARGINAL)
        self.feed(w, 6.0, [0, 0, 0], LOST)
        self.assertIsNone(w.reason(8.0))
        self.assertIsNotNone(w.reason(9.1))

    def test_zero_disables(self):
        w = SlamWatchdog(0)
        self.feed(w, 1.0, [0, 0, 0], LOST)
        self.feed(w, 100.0, [5000, 0, 0], LOST)
        self.assertIsNone(w.reason(200.0))

    def test_a_run_of_implausible_steps_is_divergence_but_one_jump_is_not(self):
        w = SlamWatchdog(3.0)
        self.feed(w, 1.0, [0, 0, 0])
        self.feed(w, 1.1, [5, 0, 0])  # one jump, as a correction would be
        self.feed(w, 1.2, [5.01, 0, 0])
        self.assertIsNone(w.reason(1.2))
        for i in range(3):
            self.feed(w, 1.3 + 0.1 * i, [10.0 + 5 * i, 0, 0])
        self.assertIn("diverged", w.reason(1.5))

    def test_jumps_at_a_recognised_place_are_allowed(self):
        w = SlamWatchdog(3.0)
        self.feed(w, 1.0, [0, 0, 0])
        for i in range(5):
            self.feed(w, 1.1 + 0.1 * i, [5.0 * (i + 1), 0, 0], flags=RECOGNISED_PLACE)
        self.assertIsNone(w.reason(1.5))

    def test_a_far_or_invalid_position_is_divergence(self):
        w = SlamWatchdog(3.0)
        self.feed(w, 1.0, [np.nan, 0, 0])
        self.assertIn("diverged", w.reason(1.0))
        w = SlamWatchdog(3.0)
        self.feed(w, 1.0, [0, 2000, 0])
        self.assertIn("diverged", w.reason(1.0))

    def test_a_new_slam_gets_time_to_initialise_and_a_silent_one_counts_as_lost(self):
        w = SlamWatchdog(3.0)
        w.reset(0.0)
        self.feed(w, 1.0, [0, 0, 0], LOST)
        self.assertIsNone(w.reason(9.0))
        self.assertIn("not initialised", w.reason(10.5))
        w.reset(20.0)
        self.feed(w, 21.0, [0, 0, 0])
        self.assertIsNone(w.reason(25.0))
        self.assertIn("no pose", w.reason(26.5))


class FakeSlam:
    def __init__(self):
        self.started = self.stopped = 0
        self.tracking_since = None
        self.keyframes = self.poses = 0
        self.error = None
        self.running = False

    def start(self):
        self.started += 1
        self.running = True
        self.tracking_since = None

    def stop(self):
        self.stopped += 1
        self.running = False

    def alive(self):
        return self.running

    def pid(self):
        return None


class ResetterTests(unittest.TestCase):
    def setUp(self):
        self.mapper = Mapper(size=0.1, max_range=4.0)
        self.mapper.cell_deg = 0.0
        self.objects = ObjectMap(np.eye(4))
        self.slam = FakeSlam()
        self.dir = tempfile.TemporaryDirectory()
        self.ply = Path(self.dir.name) / "map.ply"
        self.r = SlamResetter(self.slam, self.mapper, self.objects, 3.0, self.ply)
        self.r.start()

    def tearDown(self):
        self.dir.cleanup()

    def build_map_and_objects(self):
        for i in range(10):
            self.r.on_pose(int((1.0 + 0.1 * i) * 1e9), [0, 0, 0], np.eye(3), GOOD, 0)
        pts = np.array([[0.05, 0.05, 2.05], [0.15, 0.05, 2.05]])
        for t in (1.05, 1.15):
            self.mapper.add_cloud(int(t * 1e9), pts)
        self.mapper.drain()
        for i in range(MIN_SIGHTINGS):
            self.objects.add(int((1.05 + 0.1 * i) * 1e9), "person", (0, 0, 2.0))
        self.objects.update(self.mapper.pose_at)
        self.assertEqual(self.mapper.state()["occupied"], 2)
        self.assertEqual(self.objects.state()["objects"], 1)

    def test_a_reset_restarts_the_slam_saves_and_clears_map_trajectory_and_objects(
        self,
    ):
        self.build_map_and_objects()
        self.r.reset("test")
        self.assertEqual((self.slam.started, self.slam.stopped), (2, 1))
        st = self.mapper.state()
        self.assertEqual((st["occupied"], st["voxels"]), (0, 0))
        self.assertEqual(len(self.mapper.trajectory()), 0)
        self.assertEqual(self.mapper.pose_at(int(1.5e9))[0], "wait")  # old poses gone
        self.assertEqual(self.objects.confirmed(), [])
        self.assertTrue(segment_path(self.ply, 1).read_bytes().startswith(b"ply"))
        self.assertIn("SLAM resets: 1", self.r.status())

    def test_check_resets_when_lost_and_measures_the_reinit_time(self):
        now = time.monotonic()
        self.r.watchdog.on_pose(1, np.zeros(3), GOOD, 0, now)
        self.r.watchdog.on_pose(2, np.zeros(3), LOST, 0, now + 0.1)
        self.assertIsNone(self.r.check(now + 2.0))
        self.assertIn("lost", self.r.check(now + 3.5))
        self.assertEqual(self.r.resets, 1)
        self.slam.tracking_since = self.r._waiting_since + 1.5
        self.r.check(now + 4.0)
        self.assertEqual(self.r.reinit_s, [1.5])

    def test_a_stopped_process_is_restarted_or_raises_when_resets_are_off(self):
        self.slam.running = False
        self.assertIn("process stopped", self.r.check())
        self.assertTrue(self.slam.running)
        off = SlamResetter(FakeSlam(), self.mapper, self.objects, 0)
        with self.assertRaises(RuntimeError):
            off.check()

    def test_too_much_slam_memory_starts_a_new_run(self):
        import utils.reset as reset

        r = SlamResetter(FakeSlam(), self.mapper, self.objects, 3.0, max_rss_mib=1000)
        r.start()
        real = reset.rss_mib
        try:
            reset.rss_mib = lambda pid="self": 900.0
            self.assertIsNone(r.check(time.monotonic() + 2))
            reset.rss_mib = lambda pid="self": 1100.0
            self.assertIn("memory 1100 MiB", r.check(time.monotonic() + 4))
        finally:
            reset.rss_mib = real
        self.assertEqual(r.resets, 1)

    def test_status_while_a_reset_is_half_done(self):
        r = SlamResetter(FakeSlam(), self.mapper, self.objects, 3.0)
        r.resets = 1  # the count as another thread may see it before the record
        self.assertIsNone(r.status())
        r.reset("test")
        self.assertIn("SLAM resets: 2", r.status())

    def test_segment_names(self):
        self.assertEqual(segment_path("/x/map.ply", 2), Path("/x/map.2.ply"))


FAKE_OKVIS = """
import os, struct, sys, time
POSE = struct.Struct("<Qq12dBB")
for i in range(1, 1000):
    # the position carries the process id, so the test can tell which process a pose came from
    rec = POSE.pack(i, i * 100000000, float(os.getpid()), 0.0, 0.0, 1, 0, 0, 0, 1, 0, 0, 0, 1, 0, i % 2)
    sys.stdout.buffer.write(b"P" + rec)
    sys.stdout.buffer.flush()
    time.sleep(0.01)
"""


STUCK_OKVIS = """
import signal, time
signal.signal(signal.SIGTERM, signal.SIG_IGN)  # as okvis_live, which takes its time to stop
time.sleep(60)  # never reads its input
"""


class RunnerTests(unittest.TestCase):
    def test_stop_returns_while_a_frame_write_is_blocked_on_a_full_pipe(self):
        import threading

        with tempfile.TemporaryDirectory() as d:
            script = Path(d) / "stuck_okvis.py"
            script.write_text(STUCK_OKVIS)
            runner = OkvisRunner(Path(sys.executable), script, None, False)
            runner.start()
            writer = threading.Thread(
                target=lambda: [runner._write(b"F" * 65536) for _ in range(64)],
                daemon=True,
            )
            writer.start()
            time.sleep(
                0.5
            )  # the pipe is full and the writer waits, holding the write lock
            t0 = time.monotonic()
            runner.stop()
            self.assertLess(time.monotonic() - t0, 12)
            writer.join(timeout=5)
            self.assertFalse(writer.is_alive())

    def test_pose_records_round_trip(self):
        data = (
            pose_record(7, 123, [1.0, 2.0, 3.0], MARGINAL, KEYFRAME)
            + b"S"
            + struct.pack("<QQ", 5, 4)
        )
        got = []
        buf = bytearray(data)

        def read(n):
            out = bytes(buf[:n])
            del buf[:n]
            return out

        with self.assertRaises(EOFError):
            read_records(read, lambda *a: got.append(a), lambda *a: got.append(a))
        self.assertEqual(got[0][0:2], (7, 123))
        self.assertEqual(got[0][4:], (MARGINAL, KEYFRAME))
        self.assertEqual(got[1], (5, 4))

    def test_restart_drops_poses_of_the_old_process(self):
        with tempfile.TemporaryDirectory() as d:
            script = Path(d) / "fake_okvis.py"
            script.write_text(FAKE_OKVIS)
            # okvis_live is started as [binary, config]: here [python, fake script]
            runner = OkvisRunner(Path(sys.executable), script, None, False)
            poses = []
            runner.on_pose = lambda t_ns, p, R, q, f: poses.append((runner.pid(), p[0]))
            pids = []
            for _ in range(2):
                runner.start()
                pids.append(runner.pid())
                time.sleep(0.4)
                self.assertGreater(runner.keyframes, 0)
                self.assertIsNotNone(runner.tracking_since)
                runner.stop()
            self.assertTrue(all(float(cur) == p for cur, p in poses))
            self.assertEqual({cur for cur, _ in poses}, set(pids))


if __name__ == "__main__":
    unittest.main()
