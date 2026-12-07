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
from collections import deque
from pathlib import Path

import numpy as np

logger = logging.getLogger(__name__)

POSE = struct.Struct("<Qq12dB")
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
    """Parse okvis_live's stdout until it ends. read(n) -> bytes."""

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
            on_pose(d[1], np.array(d[2:5]), np.array(d[5:14]).reshape(3, 3), d[14])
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


class OkvisRunner:
    def __init__(self, binary: Path, config: Path, on_pose, use_imu: bool):
        self.binary = Path(binary)
        self.config = Path(config)
        self.on_pose = on_pose
        self.use_imu = use_imu
        self.proc = None
        self.received = self.accepted = 0
        self.poses = 0
        self.quality = None
        self.error = None
        self._write_lock = threading.Lock()

    def start(self):
        if not os.access(self.binary, os.X_OK):
            os.chmod(
                self.binary, 0o755
            )  # the app package does not always keep the executable bit
        self.proc = subprocess.Popen(
            [str(self.binary), str(self.config)],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
        )
        threading.Thread(target=self._read, daemon=True).start()

    def _pose(self, t_ns, p, R, quality):
        self.poses += 1
        self.quality = quality
        self.on_pose(t_ns, p, R, quality)

    def _stats(self, received, accepted):
        self.received, self.accepted = received, accepted

    def _read(self):
        try:
            read_records(self.proc.stdout.read, self._pose, self._stats)
        except EOFError:
            self.error = "okvis_live stopped"
        except ValueError as e:
            self.error = str(e)
        logger.warning("SLAM output ended: %s", self.error)

    def alive(self):
        return self.proc is not None and self.proc.poll() is None

    def _write(self, data):
        with self._write_lock:
            try:
                self.proc.stdin.write(data)
                self.proc.stdin.flush()
            except (BrokenPipeError, ValueError):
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
        if self.proc is None:
            return
        try:
            self.proc.stdin.close()
        except OSError:
            pass
        try:
            self.proc.terminate()
            self.proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            self.proc.kill()
