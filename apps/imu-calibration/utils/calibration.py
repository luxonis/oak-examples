"""Six-pose accelerometer and gyroscope calibration.

DepthAI applies the stored calibration as
    calibrated = Q @ (R @ raw) + b
where R is the IMU -> camera rotation stored in the IMU extrinsics and [Q|b] is the
accelerometer or gyroscope calibration. Inputs here are ACCELEROMETER_RAW and
GYROSCOPE_RAW samples, which are in the sensor-native frame.

The fit only assumes that gravity has the same magnitude in every pose, not that a pose
lines the camera up with gravity, so neither a device held a few degrees off nor a camera
mounted at an angle in its enclosure biases it. R comes from the camera-IMU recording
(utils.camera_imu).
"""

import logging
from dataclasses import dataclass
from typing import List, Optional, Sequence, Tuple

import numpy as np

GRAVITY = 9.80665  # m/s^2
POSE_ANGLE_TOLERANCE_DEG = 20.0
MAX_FIT_ERROR = 0.05  # m/s^2; above this the magnitude fit did not converge
MAX_SCALE_CORRECTION = 0.1  # max |scale - 1| per axis
MAX_ACCEL_BIAS = 2.0  # m/s^2
MAX_GYRO_BIAS = 0.1  # rad/s
MAX_GYRO_SPREAD = 0.02  # rad/s; a true bias is the same in every pose
FIT_ITERATIONS = 30


@dataclass(frozen=True)
class Pose:
    instruction: str
    # Direction of the measured specific force (opposite of gravity) in the camera
    # RDF frame (x right, y down, z forward) while the device rests in this pose.
    up: tuple


POSES = (
    Pose(
        "Place the camera in its natural orientation (tripod mount down), looking forward.",
        (0, -1, 0),
    ),
    Pose(
        "Rotate counter clockwise 90 degrees (seen from the front of the camera), still facing forward.",
        (-1, 0, 0),
    ),
    Pose(
        "Rotate counter clockwise another 90 degrees until the camera is upside down.",
        (0, 1, 0),
    ),
    Pose("Rotate counter clockwise another 90 degrees.", (1, 0, 0)),
    Pose("Put the camera face down on the desk.", (0, 0, -1)),
    Pose("Put the camera face up on the desk.", (0, 0, 1)),
)


@dataclass(frozen=True)
class Intrinsics:
    """Accelerometer scale and offset and gyroscope bias, in the IMU frame."""

    scale: np.ndarray
    offset: np.ndarray
    gyro_bias: np.ndarray
    fit_error: float  # worst per-pose | |calibrated| - g | in m/s^2
    problems: List[str]  # reasons not to go on; empty when the result looks sane

    def accelerometer(self, raw: np.ndarray) -> np.ndarray:
        return (raw - self.offset) * self.scale

    def stored(self, rotation: np.ndarray) -> Tuple[np.ndarray, np.ndarray]:
        """Accelerometer [Q|b] and gyroscope [I|b] for the IMU -> camera rotation."""
        # R @ diag(scale) @ (raw - offset) == Q @ (R @ raw) + b
        accel_bias = -rotation @ (self.scale * self.offset)
        accelerometer = np.hstack(
            [rotation @ np.diag(self.scale) @ rotation.T, accel_bias[:, None]]
        )
        # A static device has zero angular rate, so the bias cancels the mean rotated reading.
        gyroscope = np.hstack([np.eye(3), (-rotation @ self.gyro_bias)[:, None]])
        return accelerometer, gyroscope


def _find_problems(
    scale: np.ndarray, offset: np.ndarray, gyro_means: np.ndarray, fit_error: float
) -> List[str]:
    problems = []
    if not fit_error <= MAX_FIT_ERROR:  # also catches NaN from a diverged fit
        problems.append("The accelerometer fit did not converge. Redo the poses.")
    if np.abs(scale - 1).max() > MAX_SCALE_CORRECTION:
        problems.append("Accelerometer scale correction is larger than 10%.")
    if np.linalg.norm(scale * offset) > MAX_ACCEL_BIAS:
        problems.append(f"Accelerometer bias is larger than {MAX_ACCEL_BIAS} m/s^2.")
    if np.linalg.norm(gyro_means.mean(axis=0)) > MAX_GYRO_BIAS:
        problems.append(
            f"Gyroscope bias is larger than {MAX_GYRO_BIAS} rad/s; was the device moving?"
        )
    # A slow turn about the vertical axis leaves gravity, and so the accelerometer, unchanged.
    if np.ptp(gyro_means, axis=0).max() > MAX_GYRO_SPREAD:
        problems.append(
            "The gyroscope readings differ between poses; was the device turning?"
        )
    return problems


def _angle_deg(a: np.ndarray, b: np.ndarray) -> float:
    cos = np.dot(a, b) / (np.linalg.norm(a) * np.linalg.norm(b))
    return float(np.degrees(np.arccos(np.clip(cos, -1.0, 1.0))))


def orientation_error(
    accel_mean: np.ndarray, captured_means: Sequence[np.ndarray]
) -> Optional[str]:
    """Check the next pose against the poses already captured.

    Angles between gravity directions depend neither on the IMU mounting nor on how the
    camera sits in its enclosure, so this works before R is known.
    """
    up = np.asarray(POSES[len(captured_means)].up, dtype=float)
    for idx, captured in enumerate(captured_means):
        expected = _angle_deg(up, np.asarray(POSES[idx].up, dtype=float))
        measured = _angle_deg(accel_mean, captured)
        if abs(measured - expected) > POSE_ANGLE_TOLERANCE_DEG:
            return f"Wrong orientation: expected {expected:.0f} deg from pose {idx + 1}, measured {measured:.0f} deg."
    return None


def _fit_scale_offset(means: np.ndarray) -> Tuple[np.ndarray, np.ndarray]:
    """Per-axis scale and offset so that |scale * (raw - offset)| = g in every pose.

    Gauss-Newton, started from the classic up/down estimate of each axis.
    """
    high, low = means.max(axis=0), means.min(axis=0)
    offset = (high + low) / 2
    scale = 2 * GRAVITY / (high - low)
    for _ in range(FIT_ITERATIONS):
        centered = means - offset
        norms = np.linalg.norm(centered * scale, axis=1)
        jacobian = (
            np.hstack([scale * centered**2, -(scale**2) * centered]) / norms[:, None]
        )
        step = np.linalg.lstsq(jacobian, GRAVITY - norms, rcond=None)[0]
        scale, offset = scale + step[:3], offset + step[3:]
    return scale, offset


def fit_intrinsics(accel_means: np.ndarray, gyro_means: np.ndarray) -> Intrinsics:
    """Fit the accelerometer scale and offset and the gyroscope bias from per-pose mean raw readings (Nx3)."""
    scale, offset = _fit_scale_offset(accel_means)
    corrected = (accel_means - offset) * scale
    fit_error = float(np.abs(np.linalg.norm(corrected, axis=1) - GRAVITY).max())
    return Intrinsics(
        scale=scale,
        offset=offset,
        gyro_bias=gyro_means.mean(axis=0),
        fit_error=fit_error,
        problems=_find_problems(scale, offset, gyro_means, fit_error),
    )


if __name__ == "__main__":
    # Self-check: python3 -m utils.calibration
    from scipy.spatial.transform import Rotation

    rng = np.random.default_rng(0)
    up = np.asarray([pose.up for pose in POSES], dtype=float) * GRAVITY
    # A camera mounted 15 deg off in its enclosure: the poses do not line it up with gravity.
    mount = Rotation.from_euler("x", 15, degrees=True).as_matrix()
    rotation = Rotation.from_euler("xyz", [180, 3, -2], degrees=True).as_matrix()
    scale, offset = 1 + rng.normal(0, 0.03, 3), rng.normal(0, 0.4, 3)

    def raw_of(gravity_in_camera: np.ndarray) -> np.ndarray:
        return rotation.T @ gravity_in_camera / scale + offset

    def tilted(v: np.ndarray, degrees: float) -> np.ndarray:
        return Rotation.from_rotvec(
            np.radians(degrees) * Rotation.random(random_state=rng).apply([1, 0, 0])
        ).apply(v)

    means = np.array([raw_of(mount @ tilted(u, 5)) for u in up])  # 5 deg hand tilt
    for i in range(1, len(POSES)):
        assert orientation_error(means[i], means[:i]) is None
    result = fit_intrinsics(means, np.zeros((len(POSES), 3)))
    assert not result.problems, result.problems
    accelerometer, gyroscope = result.stored(rotation)
    q, b = accelerometer[:, :3], accelerometer[:, 3]
    for _ in range(
        100
    ):  # firmware applies Q @ (R @ raw) + b; any orientation must read g
        raw = raw_of(Rotation.random(random_state=rng).apply(up[0]))
        assert abs(np.linalg.norm(q @ (rotation @ raw) + b) - GRAVITY) < 1e-6
    assert orientation_error(means[0], means[:0]) is None
    assert orientation_error(means[0], means[:1])  # the same pose twice
    turning = np.zeros((len(POSES), 3))
    turning[2, 1] = 0.05  # slow turn during one pose
    assert fit_intrinsics(means, turning).problems
    logging.basicConfig(level=logging.INFO)
    logging.info("calibration self-check passed")
