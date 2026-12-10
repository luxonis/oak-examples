"""Calibration, sensor pairing and the pipe protocol of the native visloc-rs estimator.

The estimator runs as a subprocess (``native/visloc_slam.rs``). For every
synchronized stereo pair the host writes one JSON header line followed by the
undistorted GRAY8 images, and reads back one JSON line with the pose.
"""

import json
import logging
import os
import selectors
import shutil
import sqlite3
import subprocess
import time
from collections import deque
from pathlib import Path

import cv2
import depthai as dai
import numpy as np

logger = logging.getLogger(__name__)

WIDTH, HEIGHT = 640, 400
# Camera timestamps of one stereo pair must agree within this tolerance.
PAIR_TOLERANCE_NS = 1_000_000
# IMU history collected before the first frame is sent to the estimator. The
# device should be still during it so the IMU biases can be estimated.
IMU_WARMUP_NS = 1_000_000_000
GRAVITY = 9.81


def quaternion_to_matrix(q):
    x, y, z, w = q
    return np.array(
        [
            [1 - 2 * (y * y + z * z), 2 * (x * y - z * w), 2 * (x * z + y * w)],
            [2 * (x * y + z * w), 1 - 2 * (x * x + z * z), 2 * (y * z - x * w)],
            [2 * (x * z - y * w), 2 * (y * z + x * w), 1 - 2 * (x * x + y * y)],
        ]
    )


def matrix_to_quaternion(r):
    """Return (x, y, z, w) for a rotation matrix."""
    t = np.trace(r)
    if t > 0:
        s = 2 * np.sqrt(t + 1)
        return np.array(
            [
                (r[2, 1] - r[1, 2]) / s,
                (r[0, 2] - r[2, 0]) / s,
                (r[1, 0] - r[0, 1]) / s,
                s / 4,
            ]
        )
    i = int(np.argmax(np.diag(r)))
    j, k = (i + 1) % 3, (i + 2) % 3
    s = 2 * np.sqrt(1 + r[i, i] - r[j, j] - r[k, k])
    q = np.empty(4)
    q[i] = s / 4
    q[j] = (r[j, i] + r[i, j]) / s
    q[k] = (r[k, i] + r[i, k]) / s
    q[3] = (r[k, j] - r[j, k]) / s
    return q


def pose_matrix(pose):
    """4x4 transform from the estimator's {position, quaternion_xyzw}."""
    q = np.asarray(pose["quaternion_xyzw"], dtype=float)
    xyz = np.asarray(pose["position"], dtype=float)
    if (
        not np.isfinite(q).all()
        or not np.isfinite(xyz).all()
        or abs(np.linalg.norm(q) - 1) > 0.01
    ):
        raise ValueError("The estimator returned an invalid pose.")
    t = np.eye(4)
    t[:3, :3] = quaternion_to_matrix(q)
    t[:3, 3] = xyz
    return t


def transform_json(t):
    q = matrix_to_quaternion(t[:3, :3])
    return dict(zip(("px", "py", "pz", "qx", "qy", "qz", "qw"), [*t[:3, 3], *q]))


def to_ns(delta):
    return (
        delta.days * 86400 + delta.seconds
    ) * 1_000_000_000 + delta.microseconds * 1000


# Nominal LSM6DSV IMU position relative to CAM_A, in cm, from the board
# definitions in luxonis/depthai-boards (commit e943c8a). batch/oak_4_d.json maps
# every OAK 4 D and OAK 4 Pro variant (AF, FF, W, W-97) to one of these three
# boards; all three give the same IMU position. Used only when a unit has no
# camera-to-IMU calibration stored; the device EEPROM is never written.
_OAK4_D_IMU = {
    "rotation": [[1.0, 0.0, 0.0], [0.0, 1.0, 0.0], [0.0, 0.0, 1.0]],
    "translation_cm": [-4.4032, -0.2697, -0.2],
}
NOMINAL_IMU_BOARDS = {
    "OAK-4-D-W-97.json": _OAK4_D_IMU,
    "OAK-4-D-W.json": _OAK4_D_IMU,
    "OAK-4-D.json": _OAK4_D_IMU,
}


def nominal_imu_board(eeprom: dict):
    """Return the depthai-boards board file for an OAK 4 D / OAK 4 Pro, else None.

    Matches the product family (OAK-4-D-*, OAK-4-PRO-*, or the NG9498 main board),
    not one exact product name, then picks the lens variant's board file.
    """
    product = "".join(
        ch for ch in eeprom.get("productName", "").upper() if ch.isalnum()
    )
    board = eeprom.get("boardName", "").upper()
    family = product.startswith(("OAK4D", "OAK4PRO")) or board.startswith("NG9498")
    if not family:
        return None
    variant = product.removeprefix("OAK4D").removeprefix("OAK4").removeprefix("PRO")
    if variant.startswith("W97"):
        return "OAK-4-D-W-97.json"
    if variant.startswith("W"):
        return "OAK-4-D-W.json"
    return "OAK-4-D.json"


def ensure_imu_extrinsics(calibration: dai.CalibrationHandler):
    """Fill in nominal IMU extrinsics on OAK 4 D / Pro units that lack them.

    Returns the board file used, or None when the device has its own IMU
    calibration. Only this in-memory calibration copy changes.
    """
    eeprom = calibration.eepromToJson()
    if eeprom.get("imuExtrinsics", {}).get("toCameraSocket", -1) != -1:
        return None
    product = eeprom.get("productName") or "This device"
    board = nominal_imu_board(eeprom)
    if board is None:
        raise ValueError(
            f"{product} has no camera-to-IMU calibration, and this example knows "
            "nominal IMU positions only for OAK 4 D and OAK 4 Pro. Calibrate the "
            "IMU extrinsics or use one of those devices."
        )
    nominal = NOMINAL_IMU_BOARDS[board]
    calibration.setImuExtrinsics(
        dai.CameraBoardSocket.CAM_A,
        nominal["rotation"],
        nominal["translation_cm"],
        nominal["translation_cm"],
    )
    logger.warning(
        "%s has no camera-to-IMU calibration; using the nominal IMU position from "
        "depthai-boards board %s. Motion accuracy may be lower.",
        product,
        board,
    )
    return board


class StereoCalibration:
    """Device calibration converted to the estimator's Basalt-style JSON.

    Images are undistorted on the host to a pinhole model, which the estimator
    receives as a double-sphere camera with xi = alpha = 0.
    """

    def __init__(self, calibration: dai.CalibrationHandler, sockets):
        self.nominal_imu = ensure_imu_extrinsics(calibration)
        self.maps, self.extrinsics, intrinsics = [], [], []
        for socket in sockets:
            k = np.asarray(
                calibration.getCameraIntrinsics(
                    socket, WIDTH, HEIGHT, keepAspectRatio=False
                ),
                dtype=float,
            )
            d = np.asarray(calibration.getDistortionCoefficients(socket), dtype=float)
            t = np.asarray(
                calibration.getCameraToImuExtrinsics(
                    socket, False, dai.LengthUnit.METER
                ),
                dtype=float,
            )
            if not np.isfinite(t).all() or not np.allclose(
                t[:3, :3].T @ t[:3, :3], np.eye(3), atol=1e-4
            ):
                raise ValueError(
                    f"{socket.name} has no valid camera-to-IMU calibration."
                )
            if not np.isfinite(k).all() or min(k[0, 0], k[1, 1]) <= 0:
                raise ValueError(f"{socket.name} has invalid intrinsics.")
            model = calibration.getDistortionModel(socket)
            if model == dai.CameraModel.Fisheye:
                maps = cv2.fisheye.initUndistortRectifyMap(
                    k, d[:4], np.eye(3), k, (WIDTH, HEIGHT), cv2.CV_32FC1
                )
            elif model == dai.CameraModel.Perspective:
                maps = cv2.initUndistortRectifyMap(
                    k, d, np.eye(3), k, (WIDTH, HEIGHT), cv2.CV_32FC1
                )
            else:
                raise ValueError(
                    f"Unsupported distortion model on {socket.name}: {model}"
                )
            self.maps.append(maps)
            self.extrinsics.append(t)
            intrinsics.append(
                dict(
                    camera_type="ds",
                    intrinsics=dict(
                        fx=k[0, 0],
                        fy=k[1, 1],
                        cx=k[0, 2],
                        cy=k[1, 2],
                        xi=0.0,
                        alpha=0.0,
                    ),
                )
            )
        baseline = np.linalg.norm(self.extrinsics[0][:3, 3] - self.extrinsics[1][:3, 3])
        if not 0.005 < baseline < 0.5:
            raise ValueError(
                f"Unexpected stereo baseline from calibration: {baseline:.3f} m"
            )
        self.baseline = baseline
        identity = transform_json(np.eye(4))
        self.data = dict(
            value0=dict(
                T_imu_cam=[transform_json(t) for t in self.extrinsics],
                intrinsics=intrinsics,
                resolution=[[WIDTH, HEIGHT]] * len(sockets),
                calib_accel_bias=[0.0] * 9,
                calib_gyro_bias=[0.0] * 12,
                imu_update_rate=200,
                # Generic white-noise densities and bias random walks; not a calibration result.
                accel_noise_std=[0.05] * 3,
                gyro_noise_std=[0.005] * 3,
                accel_bias_std=[0.001] * 3,
                gyro_bias_std=[0.0001] * 3,
                T_mocap_world=identity,
                T_imu_marker=identity,
                mocap_time_offset_ns=0,
                mocap_to_imu_offset_ns=0,
                cam_time_offset_ns=0,
            )
        )

    def undistort(self, image, camera):
        if image.shape != (HEIGHT, WIDTH) or image.dtype != np.uint8:
            raise ValueError("The estimator expects 640x400 GRAY8 images.")
        return cv2.remap(image, *self.maps[camera], cv2.INTER_LINEAR)

    def camera_pose(self, result):
        """T_world_cam for the first (left) camera."""
        return pose_matrix(result["pose"]) @ self.extrinsics[0]


class StereoImuSynchronizer:
    """Pairs left/right frames by exposure-midpoint time and attaches the IMU interval.

    Accelerometer samples are interpolated at gyroscope times, never extrapolated.
    """

    def __init__(self, camera_count=2):
        self.cameras = [deque(maxlen=8) for _ in range(camera_count)]
        self.acc, self.gyro = {}, {}
        self.previous = None
        self.first_imu = None
        self.skipped = 0
        self.gyro_bias = self.accel_bias = None

    def image(self, camera, stamp, image):
        self.cameras[camera].append((stamp, image))

    def imu(self, stamp, vector, gyro=False):
        if not np.isfinite(vector).all():
            raise ValueError("Non-finite IMU sample.")
        samples = self.gyro if gyro else self.acc
        samples[stamp] = vector
        if self.first_imu is None:
            self.first_imu = stamp
        for old in [t for t in samples if t < stamp - 5_000_000_000]:
            del samples[old]

    def next(self):
        while all(self.cameras):
            stamps = [q[0][0] for q in self.cameras]
            newest = max(stamps)
            if newest - min(stamps) > PAIR_TOLERANCE_NS:
                for queue in self.cameras:
                    if newest - queue[0][0] > PAIR_TOLERANCE_NS:
                        queue.popleft()
                        self.skipped += 1
                continue
            stamp = stamps[0]
            if self.first_imu is None or stamp < self.first_imu + IMU_WARMUP_NS:
                for queue in self.cameras:
                    queue.popleft()
                continue
            if (
                not self.acc
                or not self.gyro
                or min(max(self.acc), max(self.gyro)) < stamp
            ):
                return None
            if self.gyro_bias is None:
                self._estimate_biases(stamp)
            if self.previous is not None and (
                stamp <= self.previous or stamp - self.previous > 2_000_000_000
            ):
                raise ValueError(
                    "Camera timestamps went backwards or stopped for over two seconds."
                )
            acc_times = sorted(self.acc)
            gyro_times = sorted(
                t for t in self.gyro if acc_times[0] <= t <= acc_times[-1]
            )
            start = self.previous if self.previous is not None else stamp - 50_000_000
            if acc_times[0] > start or not gyro_times or gyro_times[0] > start:
                raise ValueError("IMU history does not cover the camera interval.")
            times = [t for t in gyro_times if start < t <= stamp]
            future = next((t for t in gyro_times if t >= stamp), None)
            if not times or future is None:
                return None
            covered = [max(t for t in gyro_times if t <= start), *times, future]
            if max(np.diff(covered), default=0) > 50_000_000:
                raise ValueError("IMU gap over 50 ms.")
            acc_values = np.array([self.acc[t] for t in acc_times])
            offsets = np.array(acc_times, dtype=np.int64) - acc_times[0]

            def row(t):
                a = [
                    float(np.interp(t - acc_times[0], offsets, acc_values[:, i]))
                    for i in range(3)
                ]
                return [
                    t,
                    *(np.asarray(self.gyro[t]) - self.gyro_bias),
                    *(np.asarray(a) - self.accel_bias),
                ]

            header = dict(
                width=WIDTH,
                height=HEIGHT,
                cameras=len(self.cameras),
                timestamp_ns=stamp,
                imu=[row(t) for t in times],
                initialization_imu=row(future) if self.previous is None else None,
            )
            self.previous = stamp
            return header, [queue.popleft()[1] for queue in self.cameras]
        return None

    def _estimate_biases(self, stamp):
        """Estimate gyro and accelerometer biases from the warmup interval.

        Factory calibration does not include IMU biases. If the device was still
        during warmup, the mean gyro rate is its bias and the accelerometer
        magnitude should equal gravity. Otherwise no correction is applied.
        """
        start = stamp - IMU_WARMUP_NS
        gyro = np.array([v for t, v in self.gyro.items() if start <= t <= stamp])
        acc = np.array([v for t, v in self.acc.items() if start <= t <= stamp])
        self.gyro_bias = self.accel_bias = np.zeros(3)
        if len(gyro) < 50 or len(acc) < 50:
            logger.warning("Too few IMU samples to estimate biases; using none.")
            return
        mean_acc = acc.mean(axis=0)
        still = (
            np.linalg.norm(gyro.std(axis=0)) < 0.02
            and np.linalg.norm(acc.std(axis=0)) < 0.2
            and abs(np.linalg.norm(mean_acc) - GRAVITY) < 0.8
        )
        if not still:
            logger.warning(
                "The device moved during the first second; IMU biases are not "
                "estimated. Start the example with the device still for better tracking."
            )
            return
        self.gyro_bias = gyro.mean(axis=0)
        self.accel_bias = mean_acc - GRAVITY * mean_acc / np.linalg.norm(mean_acc)
        logger.info(
            "IMU biases from the still start: gyro %s rad/s, accelerometer %s m/s^2.",
            np.round(self.gyro_bias, 4).tolist(),
            np.round(self.accel_bias, 3).tolist(),
        )


class NativeEstimator:
    """The visloc-rs subprocess: one request and one JSON reply per frame.

    In mapping, the mapper keeps its place database (features, matches and
    optimized keyframe poses) in SQLite at ``work_db`` and only a working set in
    memory; ``save_map`` turns a copy of it into a saved map. With
    ``localize_map`` (a directory) no mapper runs and the VIO is corrected into
    that map's frame.
    """

    def __init__(
        self,
        binary,
        config,
        calibration,
        frontend,
        work_dir,
        work_db=None,
        localize_map=None,
        timeout=30,
    ):
        work_dir = Path(work_dir)
        work_dir.mkdir(parents=True, exist_ok=True)
        self.binary, self.config = Path(binary).resolve(), Path(config).resolve()
        self.calibration = calibration
        self.calibration_path = work_dir / "visloc-calibration.json"
        self.calibration_path.write_text(json.dumps(calibration.data))
        env = dict(
            os.environ,
            VISLOC_FRONTEND=frontend,
            RAYON_NUM_THREADS="4",
            MALLOC_ARENA_MAX="2",
        )
        for name in ("VISLOC_WORK_DB", "VISLOC_LOCALIZE_MAP", "VISLOC_SAVE_MAP"):
            env.pop(name, None)
        self.work_db = None
        if localize_map is not None:
            env["VISLOC_LOCALIZE_MAP"] = str(localize_map)
        elif work_db is not None:
            # A new map for every mapping run; the database holds this run only.
            self.work_db = Path(work_db)
            for stale in self.work_db.parent.glob(self.work_db.name + "*"):
                stale.unlink()
            env["VISLOC_WORK_DB"] = str(self.work_db)
        # Earlier versions kept a temporary SQLite map here.
        for stale in work_dir.glob("visloc-map.*"):
            stale.unlink()
        self.log_path = work_dir / "visloc-native.log"
        self.log = self.log_path.open("wb")
        self.process = subprocess.Popen(
            [str(self.binary), str(self.calibration_path), str(self.config)],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=self.log,
            bufsize=0,
            env=env,
        )
        self.selector = selectors.DefaultSelector()
        self.selector.register(self.process.stdout, selectors.EVENT_READ)
        self.timeout = timeout
        self.pending = bytearray()
        os.set_blocking(self.process.stdin.fileno(), False)
        os.set_blocking(self.process.stdout.fileno(), False)

    def map_bytes(self, result=None):
        """The estimator's resident memory."""
        for line in (result or {}).get("memory", []):
            if line.startswith("VmRSS:"):
                return int(line.split()[1]) * 1024
        return 0

    def save_map(self, directory, timeout=600):
        """Save the current map to ``directory`` while mapping goes on.

        Copies the mapper's database with ``VACUUM INTO``, a consistent
        snapshot taken in one read transaction while the mapper keeps writing
        (it holds every committed keyframe and the poses of the last finished
        background optimization), then builds the localization map from the
        copy in a separate, lower-priority process. Both go to
        ``directory.partial``, which replaces ``directory`` only when complete.
        Returns the builder's summary; raises ValueError with the reason.
        """
        if self.work_db is None or not self.work_db.is_file():
            raise ValueError("no map database yet; map for a few seconds first")
        directory = Path(directory)
        partial = directory.with_name(directory.name + ".partial")
        shutil.rmtree(partial, ignore_errors=True)
        partial.mkdir(parents=True)
        started = time.monotonic()
        database = partial / "database.sqlite"
        source = sqlite3.connect(self.work_db, timeout=10)
        try:
            source.execute("VACUUM INTO ?", (str(database),))
        finally:
            source.close()
        copied = time.monotonic() - started
        build = subprocess.run(
            [
                str(self.binary),
                "--build-map",
                str(self.calibration_path),
                str(self.config),
                str(database),
                str(partial),
            ],
            capture_output=True,
            text=True,
            timeout=timeout,
            env=dict(os.environ, RAYON_NUM_THREADS="2", MALLOC_ARENA_MAX="2"),
            preexec_fn=lambda: os.nice(10),
        )
        if build.returncode != 0:
            shutil.rmtree(partial, ignore_errors=True)
            reason = build.stderr.strip().splitlines()[-1:] or ["map builder failed"]
            raise ValueError(reason[0].removeprefix("Error:").strip().strip('"'))
        summary = json.loads(build.stdout.strip().splitlines()[-1])
        summary["copy_s"] = round(copied, 2)
        summary["database_bytes"] = database.stat().st_size
        previous = directory.with_name(directory.name + ".previous")
        shutil.rmtree(previous, ignore_errors=True)
        if directory.exists():
            directory.rename(previous)
        partial.rename(directory)
        shutil.rmtree(previous, ignore_errors=True)
        summary["seconds"] = round(time.monotonic() - started, 2)
        return summary

    def last_error(self):
        """The estimator's last error line from its log, if any."""
        try:
            lines = self.log_path.read_text(errors="replace").splitlines()
        except OSError:
            return None
        for line in reversed(lines):
            if line.startswith("Error:"):
                return line.removeprefix("Error:").strip().strip('"')
        return None

    def process_frame(self, header, images):
        """Send undistorted 640x400 GRAY8 images; return the estimator's reply."""
        payload = (json.dumps(header) + "\n").encode() + b"".join(
            im.tobytes() for im in images
        )
        deadline = time.monotonic() + self.timeout
        self._write(payload, deadline)
        return self._read(header, deadline)

    def _write(self, payload, deadline):
        view = memoryview(payload)
        with selectors.DefaultSelector() as writer:
            writer.register(self.process.stdin, selectors.EVENT_WRITE)
            while view:
                if not writer.select(max(0, deadline - time.monotonic())):
                    raise TimeoutError("The estimator did not accept input in time.")
                try:
                    written = os.write(self.process.stdin.fileno(), view)
                except BlockingIOError:
                    continue
                except BrokenPipeError:
                    raise RuntimeError(
                        f"The estimator exited; see {self.log_path}"
                    ) from None
                view = view[written:]

    def _read(self, header, deadline):
        while True:
            while b"\n" not in self.pending:
                if not self.selector.select(max(0, deadline - time.monotonic())):
                    raise TimeoutError("The estimator did not answer in time.")
                chunk = os.read(self.process.stdout.fileno(), 65536)
                if not chunk:
                    raise RuntimeError(
                        f"The estimator exited with {self.process.poll()}; see {self.log_path}"
                    )
                self.pending.extend(chunk)
            raw, _, rest = self.pending.partition(b"\n")
            self.pending = bytearray(rest)
            try:
                result = json.loads(raw)
            except (ValueError, UnicodeDecodeError):
                continue
            if "pose" not in result:
                continue
            if result["timestamp_ns"] != header["timestamp_ns"]:
                raise ValueError("The estimator answered for a different frame.")
            if result.get("mapper", {}).get("errors", 0):
                raise RuntimeError(
                    f"The mapper failed: {result['mapper'].get('last_error')}"
                )
            return result

    def close(self, timeout=8):
        """Close input so the estimator ends; stop it if that takes too long.

        oak-agent kills the app 10 s after SIGTERM, so the wait stays below that.
        The map database is committed per mapper packet, so stopping loses at
        most the packet in progress.
        """
        try:
            self.process.stdin.close()
            self.process.wait(timeout=timeout)
            if self.process.returncode:
                logger.warning(
                    f"The estimator exited with {self.process.returncode}; see {self.log_path}"
                )
        except subprocess.TimeoutExpired:
            logger.warning(
                "The mapper did not finish within %d s; stopping the estimator.",
                timeout,
            )
            self.process.terminate()
            try:
                self.process.wait(timeout=2)
            except subprocess.TimeoutExpired:
                self.process.kill()
                self.process.wait()
        finally:
            self.selector.close()
            self.log.close()


def tracking_valid(result, min_features=20):
    """The estimator is initialized and sees enough tracked features.

    A heuristic for display, not an accuracy or covariance estimate.
    """
    observations = result.get("observations_per_camera") or [
        len(result.get("features", []))
    ]
    return result.get("active_state_count", 0) > 0 and sum(observations) >= min_features
