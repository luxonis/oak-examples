"""okvis_live as a child process: binary records over its stdin / stdout (see okvis/okvis_live.cpp)."""

import logging
import os
import struct
import subprocess
import threading
from pathlib import Path

import numpy as np

logger = logging.getLogger(__name__)

POSE_DT = np.dtype([("id", "<u8"), ("p", "<f8", 3)])
LANDMARK_DT = np.dtype([("id", "<u8"), ("p", "<f4", 3), ("q", "<f4")])


class OkvisProcess:
    """Starts okvis_live and parses what it writes. on_record(kind, data) runs on the reader thread for
    'S' (received, accepted), 'P' (dict), 'U' (POSE_DT array) and 'L' (LANDMARK_DT array) records."""

    def __init__(self, bundle_dir: Path, config_path: Path, on_record):
        binary = bundle_dir / "okvis_live"
        if not binary.is_file():
            raise FileNotFoundError(
                f"{binary} is missing: run okvis/build.sh before building the app"
            )
        if not os.access(binary, os.X_OK):
            binary.chmod(0o755)
        env = dict(os.environ, LD_LIBRARY_PATH=str(bundle_dir / "lib"))
        self.proc = subprocess.Popen(
            [str(binary), str(config_path)],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            env=env,
        )
        self.on_record = on_record
        self.thread = threading.Thread(target=self._read, daemon=True)
        self.thread.start()

    @property
    def pid(self):
        return self.proc.pid

    def running(self):
        return self.proc.poll() is None

    def send_imu(self, samples):
        """samples: iterable of (t_ns, gyro xyz [rad/s], accel xyz [m/s^2])."""
        self._write(
            b"".join(b"I" + struct.pack("<q6d", t, *g, *a) for t, g, a in samples)
        )

    def send_frames(self, t_ns, images):
        """images: list of 2D uint8 arrays, in the camera order of the OKVIS config."""
        parts = [b"F", struct.pack("<qI", t_ns, len(images))]
        for image in images:
            parts += [
                struct.pack("<II", image.shape[1], image.shape[0]),
                np.ascontiguousarray(image).tobytes(),
            ]
        self._write(b"".join(parts))

    def _write(self, data):
        if data:
            self.proc.stdin.write(data)
            self.proc.stdin.flush()

    def close(self):
        if self.running():
            self.proc.kill()
        self.proc.wait()

    def _exact(self, n):
        buf = self.proc.stdout.read(n)
        if buf is None or len(buf) != n:
            raise EOFError
        return buf

    def _read(self):
        try:
            while True:
                kind = self._exact(1)
                if kind == b"S":
                    self.on_record("S", struct.unpack("<QQ", self._exact(16)))
                elif kind == b"P":
                    d = struct.unpack("<Qq12dB", self._exact(113))
                    self.on_record(
                        "P",
                        {
                            "id": d[0],
                            "t_ns": d[1],
                            "p": np.array(d[2:5]),
                            "R": np.array(d[5:14]).reshape(3, 3),
                            "quality": d[14],
                        },
                    )
                elif kind in (b"U", b"L"):
                    dtype = POSE_DT if kind == b"U" else LANDMARK_DT
                    (n,) = struct.unpack("<I", self._exact(4))
                    self.on_record(
                        kind.decode(),
                        np.frombuffer(self._exact(n * dtype.itemsize), dtype),
                    )
                else:
                    raise ValueError(f"unexpected record type {kind!r}")
        except EOFError:
            pass
        except ValueError as e:
            logger.error("okvis_live output is out of step: %s", e)
        logger.warning("okvis_live stopped (exit code %s)", self.proc.poll())
