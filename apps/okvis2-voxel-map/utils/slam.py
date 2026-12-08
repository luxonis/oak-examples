"""Runs the OKVIS2-X live runner (native/bin/okvis_live) as a child process and talks to it over pipes.

Frames and IMU samples go in on its stdin, poses come back on its stdout (record layout in
native/okvis_live.cpp). Timestamps are the host-synchronised DepthAI timestamps in nanoseconds, the same
clock the depth frames and detections carry, so poses can be looked up for them.
"""

import logging
import os
import struct
import subprocess
import threading
import time
from collections import deque
from pathlib import Path

import numpy as np

logger = logging.getLogger(__name__)

POSE = struct.Struct("<Qq12dBB")
LOST = 2  # tracking quality: 0 good, 1 marginal, 2 lost
KEYFRAME, RECOGNISED_PLACE = 1, 2  # pose record flags
STATS = struct.Struct("<QQ")


def encode_frames(t_ns, images):
    """'F' record: one gray8 image per camera, all with the timestamp t_ns."""
    parts = [b"F", struct.pack("<qI", int(t_ns), len(images))]
    for image in images:
        image = np.ascontiguousarray(image, dtype=np.uint8)
        parts.append(struct.pack("<II", image.shape[1], image.shape[0]))
        parts.append(image.tobytes())
    return b"".join(parts)


def encode_imu(t_ns, gyro, accel):
    """'I' record: gyro [rad/s] and accelerometer [m/s^2] in the IMU frame."""
    return b"I" + struct.pack("<q6d", int(t_ns), *gyro, *accel)


def read_records(read, on_pose, on_stats):
    """Parse okvis_live's stdout until it ends. read(n) -> bytes.
    on_pose(id, t_ns, p_WS, R_WS, quality, flags), on_stats(frames_received, frames_accepted)."""

    def exact(n):
        buf = b""
        while len(buf) < n:
            chunk = read(n - len(buf))
            if not chunk:
                raise EOFError
            buf += chunk
        return buf

    while True:
        kind = exact(1)
        if kind == b"P":
            d = POSE.unpack(exact(POSE.size))
            on_pose(
                d[0],
                d[1],
                np.array(d[2:5]),
                np.array(d[5:14]).reshape(3, 3),
                d[14],
                d[15],
            )
        elif kind == b"S":
            on_stats(*STATS.unpack(exact(STATS.size)))
        else:
            raise ValueError(f"unexpected record type {kind!r} from okvis_live")


class FramePairer:
    """Pairs left and right frames by device timestamp (the pair is hardware-synchronised)."""

    def __init__(self, threshold_s=0.005):
        self.threshold_s = threshold_s
        self.left = deque(maxlen=4)
        self.right = deque(maxlen=4)

    def add(self, side, frame):
        (self.left if side == 0 else self.right).append(frame)

    def pop(self):
        while self.left and self.right:
            tl = self.left[0].getTimestampDevice().total_seconds()
            tr = self.right[0].getTimestampDevice().total_seconds()
            if abs(tl - tr) <= self.threshold_s:
                return self.left.popleft(), self.right.popleft()
            (self.left if tl < tr else self.right).popleft()
        return None


def rss_mib(pid="self"):
    """Resident memory of a process [MiB], or None when it is gone."""
    try:
        with open(f"/proc/{pid}/status") as f:
            for line in f:
                if line.startswith("VmRSS:"):
                    return int(line.split()[1]) / 1024
    except OSError:
        pass
    return None


class SlamWatchdog:
    """Decides when the SLAM has to start over: tracking LOST for longer than lost_s, or a diverged estimate
    (implausible speed for several poses in a row, or a position far out). All times are monotonic seconds."""

    MAX_SPEED_M_S = 8.0  # faster than a hand-held camera moves
    BAD_STEPS = (
        3  # consecutive implausible steps; a loop closure correction is a single jump
    )
    MAX_DISTANCE_M = 1000.0
    STARTUP_S = 10.0  # a new SLAM gets at least this long to initialise before it counts as lost
    SILENT_S = 5.0  # no pose at all for this long (and at least lost_s) counts as lost

    def __init__(self, lost_s):
        self.lost_s = float(lost_s)
        self.reset(0.0)

    def reset(self, now):
        self.started = now
        self.last_pose_at = now
        self.tracked = False  # has the current SLAM tracked at all
        self.lost_since = None
        self.last = None  # (t_ns, p) of the previous pose
        self.bad_steps = 0
        self.diverged = None  # reason, once diverged

    def on_pose(self, t_ns, p, quality, flags, now):
        p = np.asarray(p, float)
        self.last_pose_at = now
        if quality >= LOST:
            if self.lost_since is None:
                self.lost_since = now
        else:
            self.lost_since = None
            self.tracked = True
        if not np.isfinite(p).all() or np.linalg.norm(p) > self.MAX_DISTANCE_M:
            self.diverged = f"position {np.round(p, 1).tolist()} m"
        elif self.last is not None and t_ns > self.last[0]:
            dt = (t_ns - self.last[0]) * 1e-9
            step = float(np.linalg.norm(p - self.last[1]))
            speed = step / dt
            if speed > self.MAX_SPEED_M_S and not flags & RECOGNISED_PLACE:
                self.bad_steps += 1
                if self.bad_steps >= self.BAD_STEPS:
                    self.diverged = (
                        f"speed {speed:.1f} m/s ({step:.2f} m in {dt * 1000:.0f} ms, "
                        f"now at {np.round(p, 2).tolist()} m)"
                    )
            else:
                self.bad_steps = 0
        self.last = (t_ns, p)

    def reason(self, now):
        """Why the SLAM should be reset now, or None."""
        if self.lost_s <= 0:
            return None
        if self.diverged:
            return "diverged: " + self.diverged
        if self.tracked:
            silent = now - self.last_pose_at
            if silent >= max(self.lost_s, self.SILENT_S):
                return f"no pose for {silent:.1f} s"
            if self.lost_since is not None and now - self.lost_since >= self.lost_s:
                return f"lost for {now - self.lost_since:.1f} s"
        elif now - self.started >= max(self.lost_s, self.STARTUP_S):
            return f"not initialised after {now - self.started:.1f} s"
        return None


class OkvisRunner:
    """okvis_live as a child process. restart() starts a fresh one (new SLAM world frame, memory freed); poses
    of an earlier process that are still in its pipe are dropped."""

    def __init__(self, binary: Path, config: Path, on_pose, use_imu: bool):
        self.binary = Path(binary)
        self.config = Path(config)
        self.on_pose = on_pose
        self.use_imu = use_imu
        self.proc = None
        self.generation = 0
        self.started_at = None
        self.received = self.accepted = 0  # of the current process
        self.poses = self.keyframes = 0  # of the current process
        self.quality = None
        self.tracking_since = (
            None  # monotonic time of the first tracked pose of the current process
        )
        self.error = None
        self._last_id = None
        self._lock = (
            threading.Lock()
        )  # generation and the counters of the current process
        self._write_lock = threading.Lock()  # writes to the process

    def start(self):
        if not os.access(self.binary, os.X_OK):
            os.chmod(
                self.binary, 0o755
            )  # the app package does not always keep the executable bit
        with self._lock:
            self.generation += 1
            self.received = self.accepted = self.poses = self.keyframes = 0
            self.quality = self.tracking_since = self.error = self._last_id = None
            self.proc = subprocess.Popen(
                [str(self.binary), str(self.config)],
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
            )
            self.started_at = time.monotonic()
            proc, generation = self.proc, self.generation
        threading.Thread(
            target=self._read, args=(proc, generation), daemon=True
        ).start()

    def restart(self):
        self.stop()
        self.start()

    def pid(self):
        return self.proc.pid if self.proc is not None else None

    def _read(self, proc, generation):
        def current():
            return generation == self.generation

        def pose(pose_id, t_ns, p, R, quality, flags):
            with self._lock:
                if not current():
                    return
                self.poses += 1
                self.quality = quality
                if quality < LOST and self.tracking_since is None:
                    self.tracking_since = time.monotonic()
                if flags & KEYFRAME and pose_id != self._last_id:
                    self.keyframes += 1
                self._last_id = pose_id
                self.on_pose(t_ns, p, R, quality, flags)

        def stats(received, accepted):
            if current():
                self.received, self.accepted = received, accepted

        try:
            read_records(proc.stdout.read, pose, stats)
            error = "okvis_live stopped"
        except EOFError:
            error = "okvis_live stopped"
        except (ValueError, OSError) as e:
            error = str(e)
        if current():
            self.error = error
            logger.warning("SLAM output ended: %s", error)

    def alive(self):
        return self.proc is not None and self.proc.poll() is None

    def _write(self, data):
        with self._write_lock:
            proc = self.proc
            if proc is None:
                return
            try:
                proc.stdin.write(data)
                proc.stdin.flush()
            except (BrokenPipeError, ValueError, OSError):
                self.error = self.error or "okvis_live closed its input"

    def send_frames(self, left, right):
        t_ns = int(left.getTimestamp().total_seconds() * 1e9)
        self._write(encode_frames(t_ns, [left.getFrame(), right.getFrame()]))

    def send_imu(self, packets):
        if not self.use_imu:
            return
        out = []
        for pk in packets:
            g, a = pk.gyroscope, pk.acceleroMeter
            t_ns = int(g.getTimestamp().total_seconds() * 1e9)
            out.append(encode_imu(t_ns, (g.x, g.y, g.z), (a.x, a.y, a.z)))
        if out:
            self._write(b"".join(out))

    def stop(self):
        with self._lock:
            proc, self.proc = self.proc, None
            self.generation += 1  # poses still in the old pipe are dropped
        if proc is None:
            return
        # End the process before touching its input: a frame write may be blocked on a full pipe while holding
        # the write lock, and it only returns (with a broken pipe) once the process is gone.
        try:
            proc.terminate()
            proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait(timeout=5)
        except OSError:
            pass
        with self._write_lock:
            for pipe in (proc.stdin, proc.stdout):
                try:
                    pipe.close()
                except OSError:
                    pass
