"""Pose of the IMU relative to a camera, and their time shift, from a recording of an
AprilGrid while the device is tilted around all axes and shifted in all directions.

Python port of CameraImuCalibration of Luxonis Dynamic Calibration, which follows Kalibr
(Furgale et al., IROS 2013): the IMU (body) pose is a uniform cubic B-spline in time,
fitted jointly to the grid corners and the IMU samples with Levenberg-Marquardt. The IMU
biases are constant: a recording lasts about a minute.

Conventions: a point X in the target (world) frame is X_c = R (R_wb^T (X - p)) + t in the
camera, where (p, R_wb) is the body pose and (R, t) the IMU -> camera transform.
"""

from dataclasses import dataclass, replace
from typing import Callable, List, Optional, Tuple

import numpy as np
from scipy.linalg import solve, solveh_banded
from scipy.spatial.transform import Rotation

from utils.aprilgrid import Detection

GRAVITY = 9.80665
KNOTS_PER_SECOND = 100.0
PADDING = 0.06  # s the spline reaches beyond the images, so the time shift can move
# s searched by the correlation prior; camera and IMU share the device clock
MAX_TIME_SHIFT = 0.5
MAX_TIME_SHIFT_CHANGE = 0.03  # s, from the correlation prior
INITIAL_SMOOTHING = 1e-4
MAX_ITERATIONS = 50
GYRO_NOISE_DENSITY = 0.005  # rad/s/sqrt(Hz), on the large side for consumer MEMS IMUs
ACCEL_NOISE_DENSITY = 0.01  # m/s^2/sqrt(Hz)
MIN_IMAGES = 10
# Observations per vectorized block; bounds the memory of the local Hessians.
CHUNK = 2000

# Uniform cubic B-spline: weights of the 4 coefficients of a segment = [1, u, u^2, u^3] @ _B.
_B = np.array([[1, 4, 1, 0], [-3, 0, 3, 0], [3, -6, 3, 0], [-1, 3, -3, 1]]) / 6.0
# Border unknowns, shared by all observations.
_GRAVITY, _ROTATION, _TRANSLATION, _SHIFT, _GYRO_BIAS, _ACCEL_BIAS = (
    slice(0, 2),
    slice(2, 5),
    slice(5, 8),
    slice(8, 9),
    slice(9, 12),
    slice(12, 15),
)
_BORDER = 15
_BLOCK = 24  # spline unknowns one observation touches: 4 coefficients x 6


class CalibrationError(ValueError):
    pass


@dataclass(frozen=True)
class Result:
    rotation: np.ndarray  # 3x3 IMU -> camera
    translation: np.ndarray  # IMU origin in the camera frame, metres
    # s; added to a camera timestamp it gives the IMU time of that moment
    time_shift: float
    gravity_in_target: np.ndarray
    gyro_bias: np.ndarray  # rad/s, IMU frame
    accel_bias: np.ndarray  # m/s^2, IMU frame
    images: int
    reprojection_px: float  # mean residual norms
    gyro_error: float
    accel_error: float


def _skew(v):
    z = np.zeros(v.shape[:-1])
    x, y, w = v[..., 0], v[..., 1], v[..., 2]
    return np.stack(
        [np.stack([z, -w, y], -1), np.stack([w, z, -x], -1), np.stack([-y, x, z], -1)],
        -2,
    )


def _series(v):
    """sin(a)/a, (1-cos(a))/a^2, (a-sin(a))/a^3 of the angle a = |v|."""
    a2 = np.sum(v * v, axis=-1)
    small = a2 < 1e-6
    a = np.sqrt(np.where(small, 1.0, a2))
    return (
        np.where(small, 1 - a2 / 6, np.sin(a) / a),
        np.where(small, 0.5 - a2 / 24, (1 - np.cos(a)) / np.where(small, 1.0, a2)),
        np.where(
            small, 1 / 6 - a2 / 120, (a - np.sin(a)) / (np.where(small, 1.0, a2) * a)
        ),
    )


def _exp(v):
    s0, s1, _ = _series(v)
    k = _skew(v)
    return np.eye(3) + s0[..., None, None] * k + s1[..., None, None] * (k @ k)


def _body_rate(v, rate):
    """Angular velocity in the rotated frame of exp(v), given v and its time derivative."""
    _, s1, s2 = _series(v)
    once = np.cross(v, rate)
    return rate - s1[..., None] * once + s2[..., None] * np.cross(v, once)


def _gravity_tangent(g):
    """3x2: two axes across the gravity; turning it about them covers its two degrees of freedom."""
    u = g / np.linalg.norm(g)
    i = int(np.argmax(np.abs(u)))
    first = np.zeros(3)
    first[(i + 1) % 3], first[i] = u[i], -u[(i + 1) % 3]
    first /= np.linalg.norm(first)
    return np.stack([first, np.cross(u, first)], axis=1)


class _Basis:
    def __init__(self, start: float, end: float, segments: int):
        self.start, self.end, self.segments = start, end, segments
        self.step = (end - start) / segments
        self.count = segments + 3

    def contains(self, t):
        return (t >= self.start) & (t <= self.end)

    def weights(self, t, derivative=0):
        """(first coefficient per row, (n, 4) weights of the derivative)."""
        x = (np.asarray(t, dtype=float) - self.start) / self.step
        segment = np.clip(np.floor(x), 0, self.segments - 1).astype(int)
        u = x - segment
        one, zero = np.ones_like(u), np.zeros_like(u)
        powers = [
            [one, u, u * u, u**3],
            [zero, one, 2 * u, 3 * u * u],
            [zero, zero, 2 * one, 6 * u],
        ][derivative]
        return segment, np.stack(powers, -1) @ _B / self.step**derivative

    def evaluate(self, coefficients, t, derivative=0):
        segment, w = self.weights(t, derivative)
        return np.einsum("nk,nkd->nd", w, coefficients[segment[:, None] + np.arange(4)])

    def segment_integral(self, derivative):
        """4x4 integral over one segment of the products of the weights of the derivative."""
        nodes, gauss = np.polynomial.legendre.leggauss(4)
        _, w = self.weights(self.start + (nodes + 1) / 2 * self.step, derivative)
        return (w.T * gauss) @ w * self.step / 2


def _add_band(band, first, blocks):
    """Adds square blocks (n, m, m) at rows/columns first.. into lower banded storage."""
    m = blocks.shape[1]
    i, j = np.tril_indices(m)
    rows, cols = first[:, None] + i, first[:, None] + j
    index = ((rows - cols) * band.shape[1] + cols).ravel()
    band += np.bincount(index, blocks[:, i, j].ravel(), band.size).reshape(band.shape)


def _fit_spline(basis, times, values, padding_values=None):
    """Spline coefficients (count, 6) through the values, slightly smoothed."""
    if padding_values is not None:
        times = np.concatenate([[basis.start, basis.end], times])
        values = np.concatenate([padding_values, values])
    band = np.zeros((4, basis.count))
    rhs = np.zeros((basis.count, values.shape[1]))
    segment, w = basis.weights(times)
    _add_band(band, segment, w[:, :, None] * w[:, None, :])
    np.add.at(rhs, segment[:, None] + np.arange(4), w[:, :, None] * values[:, None, :])
    smoothing = INITIAL_SMOOTHING * basis.segment_integral(2)
    _add_band(
        band,
        np.arange(basis.segments),
        np.broadcast_to(smoothing, (basis.segments, 4, 4)),
    )
    band[0] += 1e-12
    return solveh_banded(band, rhs, lower=True)


def _continuous(rotvecs):
    """Removes the jumps by full turns between neighbouring rotation vectors."""
    out = rotvecs.copy()
    for i in range(1, len(out)):
        angle = np.linalg.norm(out[i])
        if angle < 1e-9:
            continue
        axis = out[i] / angle
        turns = np.round((axis @ out[i - 1] - angle) / (2 * np.pi))
        out[i] = axis * (angle + 2 * np.pi * turns)
    return out


@dataclass(frozen=True)
class _State:
    coefficients: np.ndarray  # (count, 6): body position, rotation vector
    gravity: np.ndarray
    rotation: np.ndarray
    translation: np.ndarray
    shift: float  # added to the image times, on top of the prior
    gyro_bias: np.ndarray
    accel_bias: np.ndarray


def _jacobian(f, local, step=1e-6):
    """Derivatives of the residuals f(local), row by row, by central differences."""
    columns = []
    for k in range(local.shape[1]):
        plus, minus = local.copy(), local.copy()
        plus[:, k] += step
        minus[:, k] -= step
        columns.append((f(plus) - f(minus)) / (2 * step))
    return np.stack(columns, -1)


class _Problem:
    def __init__(
        self,
        basis,
        image_times,
        points,
        normal,
        mask,
        focal,
        imu_times,
        gyro,
        accel,
        rate,
    ):
        self.basis = basis
        self.image_times, self.points, self.normal, self.mask = (
            image_times,
            points,
            normal,
            mask,
        )
        self.focal = focal
        self.imu_times, self.gyro, self.accel = imu_times, gyro, accel
        self.gyro_weight = 1 / (GYRO_NOISE_DENSITY * np.sqrt(rate))
        self.accel_weight = 1 / (ACCEL_NOISE_DENSITY * np.sqrt(rate))
        self.corners = int(mask.sum())

    # Residuals of one observation type from per-row local values.
    def _image_residuals(self, rows, rotation):
        def f(local):
            r_wb = _exp(local[:, 3:6])
            r = _exp(local[:, 6:9]) @ rotation
            body = np.einsum(
                "nji,nmj->nmi", r_wb, self.points[rows] - local[:, None, :3]
            )
            camera = np.einsum("nij,nmj->nmi", r, body) + local[:, None, 9:12]
            z = np.where(self.mask[rows], camera[..., 2], 1.0)
            if (z < 1e-3).any():
                raise CalibrationError(
                    "The target moved behind the camera during the solve."
                )
            error = (camera[..., :2] / z[..., None] - self.normal[rows]) * self.focal
            return (error * self.mask[rows][..., None]).reshape(len(local), -1)

        return f

    def _imu_residuals(self, rows, gravity):
        tangent = _gravity_tangent(gravity)

        def f(local):
            rate = _body_rate(local[:, 0:3], local[:, 3:6])
            g = np.einsum("nij,j->ni", _exp(local[:, 9:11] @ tangent.T), gravity)
            force = np.einsum("nji,nj->ni", _exp(local[:, 0:3]), local[:, 6:9] - g)
            return np.concatenate(
                [
                    (rate + local[:, 11:14] - self.gyro[rows]) * self.gyro_weight,
                    (force + local[:, 14:17] - self.accel[rows]) * self.accel_weight,
                ],
                axis=1,
            )

        return f

    def evaluate(self, state, system=True):
        """(cost, statistics, normal equations or None). Raises CalibrationError when the state is invalid."""
        times = self.image_times + state.shift
        if not self.basis.contains(times).all():
            raise CalibrationError("The time shift left the recording.")
        count = self.basis.count * 6
        band = np.zeros((_BLOCK, count))
        cross = np.zeros((count, _BORDER))
        border = np.zeros((_BORDER, _BORDER))
        gradient = np.zeros(count + _BORDER)
        cost, stats = 0.0, {}

        def accumulate(first, residuals, jac_coef, jac_border):
            jac = np.concatenate([jac_coef, jac_border], axis=2)
            hessian = np.einsum("nri,nrj->nij", jac, jac)
            slope = np.einsum("nri,nr->ni", jac, residuals)
            _add_band(band, 6 * first, hessian[:, :_BLOCK, :_BLOCK])
            rows = 6 * first[:, None] + np.arange(_BLOCK)
            np.add.at(cross, rows, hessian[:, :_BLOCK, _BLOCK:])
            np.add.at(gradient, rows, slope[:, :_BLOCK])
            border[:] += hessian[:, _BLOCK:, _BLOCK:].sum(0)
            gradient[count:] += slope[:, _BLOCK:].sum(0)

        reprojection = 0.0
        for rows in np.array_split(np.arange(len(times)), max(1, len(times) // CHUNK)):
            first, w0 = self.basis.weights(times[rows])
            coef = state.coefficients[first[:, None] + np.arange(4)]
            pose = np.einsum("nk,nkd->nd", w0, coef)
            local = np.column_stack(
                [
                    pose,
                    np.zeros((len(rows), 3)),
                    np.tile(state.translation, (len(rows), 1)),
                ]
            )
            f = self._image_residuals(rows, state.rotation)
            residuals = f(local)
            if system:
                jac = _jacobian(f, local)
                velocity = self.basis.evaluate(state.coefficients, times[rows], 1)
                jac_coef = (w0[:, None, :, None] * jac[:, :, None, :6]).reshape(
                    len(rows), -1, _BLOCK
                )
                jac_border = np.zeros(jac.shape[:2] + (_BORDER,))
                jac_border[..., _ROTATION] = jac[..., 6:9]
                jac_border[..., _TRANSLATION] = jac[..., 9:12]
                jac_border[..., _SHIFT] = np.einsum(
                    "nrk,nk->nr", jac[..., :6], velocity
                )[..., None]
                accumulate(first, residuals, jac_coef, jac_border)
            cost += float(np.sum(residuals**2))
            reprojection += float(
                np.linalg.norm(residuals.reshape(len(rows), -1, 2), axis=2).sum()
            )
        stats["reprojection_px"] = reprojection / self.corners

        inside = np.flatnonzero(self.basis.contains(self.imu_times))
        gyro_error = accel_error = 0.0
        for rows in np.array_split(inside, max(1, len(inside) // CHUNK)):
            t = self.imu_times[rows]
            first, w0 = self.basis.weights(t, 0)
            _, w1 = self.basis.weights(t, 1)
            _, w2 = self.basis.weights(t, 2)
            coef = state.coefficients[first[:, None] + np.arange(4)]
            n = len(rows)
            local = np.column_stack(
                [
                    np.einsum("nk,nkd->nd", w0, coef[..., 3:]),
                    np.einsum("nk,nkd->nd", w1, coef[..., 3:]),
                    np.einsum("nk,nkd->nd", w2, coef[..., :3]),
                    np.zeros((n, 2)),
                    np.tile(state.gyro_bias, (n, 1)),
                    np.tile(state.accel_bias, (n, 1)),
                ]
            )
            f = self._imu_residuals(rows, state.gravity)
            residuals = f(local)
            cost += float(np.sum(residuals**2))
            if system:
                jac = _jacobian(f, local)
                jac_coef = np.zeros((n, 6, 4, 6))
                jac_coef[..., 3:] = w0[:, None, :, None] * jac[:, :, None, 0:3]
                jac_coef[..., 3:] += w1[:, None, :, None] * jac[:, :, None, 3:6]
                jac_coef[..., :3] = w2[:, None, :, None] * jac[:, :, None, 6:9]
                jac_border = np.zeros((n, 6, _BORDER))
                jac_border[..., _GRAVITY] = jac[..., 9:11]
                jac_border[..., _GYRO_BIAS] = jac[..., 11:14]
                jac_border[..., _ACCEL_BIAS] = jac[..., 14:17]
                accumulate(first, residuals, jac_coef.reshape(n, 6, _BLOCK), jac_border)
            gyro_error += (
                float(np.linalg.norm(residuals[:, :3], axis=1).sum()) / self.gyro_weight
            )
            accel_error += (
                float(np.linalg.norm(residuals[:, 3:], axis=1).sum())
                / self.accel_weight
            )
        stats["gyro_error"] = gyro_error / max(1, len(inside))
        stats["accel_error"] = accel_error / max(1, len(inside))
        return cost, stats, (band, cross, border, gradient) if system else None

    def step(self, system, damping):
        """Solves the damped normal equations; the border is eliminated with its Schur complement."""
        band, cross, border, gradient = system
        count = band.shape[1]
        scale = np.maximum(np.concatenate([band[0], np.diag(border)]), 1e-9)
        damped = band.copy()
        damped[0] += damping * scale[:count]
        damped_border = border + np.diag(damping * scale[count:])
        solved = solveh_banded(
            damped, np.column_stack([cross, gradient[:count]]), lower=True
        )
        schur = damped_border - cross.T @ solved[:, :_BORDER]
        border_step = solve(
            schur, -gradient[count:] + cross.T @ solved[:, _BORDER], assume_a="sym"
        )
        return -solved[:, _BORDER] - solved[:, :_BORDER] @ border_step, border_step

    def update(self, state, spline_step, border_step):
        turn = _gravity_tangent(state.gravity) @ border_step[_GRAVITY]
        rotation = _exp(border_step[_ROTATION]) @ state.rotation
        return replace(
            state,
            coefficients=state.coefficients + spline_step.reshape(-1, 6),
            gravity=_exp(turn) @ state.gravity,
            rotation=Rotation.from_matrix(rotation).as_matrix(),  # re-orthonormalized
            translation=state.translation + border_step[_TRANSLATION],
            shift=state.shift + float(border_step[_SHIFT][0]),
            gyro_bias=state.gyro_bias + border_step[_GYRO_BIAS],
            accel_bias=state.accel_bias + border_step[_ACCEL_BIAS],
        )


def _time_shift_prior(basis, camera_coefficients, imu_times, gyro):
    """Shift of the gyroscope against the camera, from how well their rotation speeds agree."""
    start, end = max(basis.start, imu_times[0]), min(basis.end, imu_times[-1])
    step = (imu_times[-1] - imu_times[0]) / (len(imu_times) - 1)
    count = int((end - start) / step)
    if count < 10:
        return 0.0
    t = start + (np.arange(count) + 0.5) * step
    pose = basis.evaluate(camera_coefficients, t)
    rate = basis.evaluate(camera_coefficients, t, 1)
    from_camera = np.linalg.norm(_body_rate(pose[:, 3:], rate[:, 3:]), axis=1)
    from_imu = np.linalg.norm(
        np.column_stack([np.interp(t, imu_times, axis) for axis in gyro.T]), axis=1
    )
    best, best_correlation = 0, -1.0
    limit = min(count // 2, int(MAX_TIME_SHIFT / step))
    for shift in range(-limit, limit + 1):
        overlap = count - abs(shift)
        a = from_camera[max(0, -shift) :][:overlap]
        b = from_imu[max(0, shift) :][:overlap]
        a, b = a - a.mean(), b - b.mean()
        correlation = a @ b / max(1e-12, np.linalg.norm(a) * np.linalg.norm(b))
        if correlation > best_correlation:
            best, best_correlation = shift, correlation
    return best * step


def calibrate(
    detections: List[Tuple[float, Detection]],
    focal: Tuple[float, float],
    gyro_times: np.ndarray,
    gyro: np.ndarray,
    accel_times: np.ndarray,
    accel: np.ndarray,
    progress: Optional[Callable[[int, int], bool]] = None,
) -> Result:
    """detections: [(time s, Detection)] of the camera; IMU samples in s on the same clock, in the IMU frame.

    The accelerometer is interpolated to the gyroscope times. Raises CalibrationError.
    """
    detections = sorted(detections, key=lambda d: d[0])
    if len(detections) < MIN_IMAGES or detections[-1][0] - detections[0][0] < 1.0:
        raise CalibrationError(
            "The target was seen in too few images. Keep it in view while moving."
        )
    order = np.argsort(gyro_times)
    imu_times, gyro = (
        np.asarray(gyro_times, float)[order],
        np.asarray(gyro, float)[order],
    )
    accel_order = np.argsort(accel_times)
    accel_times = np.asarray(accel_times, float)[accel_order]
    accel = np.asarray(accel, float)[accel_order]
    inside = (imu_times >= accel_times[0]) & (imu_times <= accel_times[-1])
    imu_times, gyro = imu_times[inside], gyro[inside]
    if (
        len(imu_times) < 100
        or imu_times[-1] <= detections[0][0]
        or imu_times[0] >= detections[-1][0]
    ):
        raise CalibrationError("The IMU sent too little data during the recording.")
    accel = np.column_stack(
        [np.interp(imu_times, accel_times, axis) for axis in np.asarray(accel).T]
    )
    rate = (len(imu_times) - 1) / (imu_times[-1] - imu_times[0])

    # The world is the target, turned so that the rotation vectors stay small and far from a full turn.
    poses = [d.target_to_camera for _, d in detections]
    target_to_world = (
        Rotation.from_matrix([p[:3, :3] for p in poses]).mean().as_matrix()
    )
    image_times = np.array([t for t, _ in detections])
    corners = max(len(d.points) for _, d in detections)
    points = np.zeros((len(detections), corners, 3))
    normal = np.zeros((len(detections), corners, 2))
    mask = np.zeros((len(detections), corners), bool)
    for i, (_, d) in enumerate(detections):
        points[i, : len(d.points)] = d.points @ target_to_world.T
        normal[i, : len(d.points)] = d.normalized
        mask[i, : len(d.points)] = True
    camera_to_world = [np.linalg.inv(p) for p in poses]
    positions = np.array([target_to_world @ c[:3, 3] for c in camera_to_world])
    camera_rotations = np.array([target_to_world @ c[:3, :3] for c in camera_to_world])

    def body_poses(rotation):
        rotvecs = Rotation.from_matrix(camera_rotations @ rotation).as_rotvec()
        return np.column_stack([positions, _continuous(rotvecs)])

    def basis_over(times, padding):
        start, end = times[0] - padding, times[-1] + padding
        return _Basis(start, end, max(1, round((end - start) * KNOTS_PER_SECOND)))

    # Starting values: the time shift from the rotation speed, then the rotation and the gyroscope bias
    # from the rotation rates, then the gravity from the mean force.
    camera_basis = basis_over(image_times, 0.0)
    camera_spline = _fit_spline(camera_basis, image_times, body_poses(np.eye(3)))
    shift_prior = _time_shift_prior(camera_basis, camera_spline, imu_times, gyro)
    usable = camera_basis.contains(imu_times - shift_prior)
    if usable.sum() < 100:
        raise CalibrationError("The IMU sent too little data during the recording.")
    t = imu_times[usable] - shift_prior
    pose = camera_basis.evaluate(camera_spline, t)
    camera_rate = _body_rate(
        pose[:, 3:], camera_basis.evaluate(camera_spline, t, 1)[:, 3:]
    )
    mean_camera, mean_imu = camera_rate.mean(0), gyro[usable].mean(0)
    u, singular, vt = np.linalg.svd(
        (camera_rate - mean_camera).T @ (gyro[usable] - mean_imu) / len(t)
    )
    if singular[1] < 1e-4:
        raise CalibrationError(
            "The device turned about one axis only. Tilt it around all three axes."
        )
    rotation = u @ np.diag([1, 1, np.linalg.det(u @ vt)]) @ vt
    force = np.einsum("nij,nj->i", _exp(pose[:, 3:]) @ rotation, accel[usable])

    image_times = image_times + shift_prior  # on the IMU clock from here on
    basis = basis_over(image_times, PADDING)
    initial = body_poses(rotation)
    state = _State(
        coefficients=_fit_spline(basis, image_times, initial, initial[[0, -1]]),
        gravity=-force / np.linalg.norm(force) * GRAVITY,
        rotation=rotation,
        translation=np.zeros(3),
        shift=0.0,
        gyro_bias=mean_imu - rotation.T @ mean_camera,
        accel_bias=np.zeros(3),
    )
    problem = _Problem(
        basis,
        image_times,
        points,
        normal,
        mask,
        np.asarray(focal, float),
        imu_times,
        gyro,
        accel,
        rate,
    )

    # Levenberg-Marquardt
    cost, stats, system = problem.evaluate(state)
    damping, converged = 1e-5, False
    for iteration in range(MAX_ITERATIONS):
        if progress and not progress(iteration, MAX_ITERATIONS):
            raise CalibrationError("Cancelled.")
        accepted = False
        while not accepted and damping < 1e12:
            next_cost = np.inf
            try:
                candidate = problem.update(state, *problem.step(system, damping))
                if abs(candidate.shift) <= MAX_TIME_SHIFT_CHANGE:
                    next_cost, next_stats, _ = problem.evaluate(candidate, system=False)
            except (CalibrationError, np.linalg.LinAlgError):
                pass
            if next_cost <= cost:
                converged = cost - next_cost < 1e-6 * cost
                state, accepted = candidate, True
                damping = max(damping * 0.1, 1e-12)
            else:
                damping *= 10
        if not accepted:
            converged = iteration > 0  # no step lowers the cost any further
            break
        if converged:
            stats = next_stats
            break
        cost, stats, system = problem.evaluate(state)
    if not converged:
        raise CalibrationError(
            "The calibration did not converge. Record again with smoother motion."
        )

    return Result(
        rotation=state.rotation,
        translation=state.translation,
        time_shift=shift_prior + state.shift,
        gravity_in_target=target_to_world.T @ state.gravity,
        gyro_bias=state.gyro_bias,
        accel_bias=state.accel_bias,
        images=len(detections),
        **stats,
    )


def _solve_saved(path: str, tag_cm: float) -> Result:
    """Solve a recording the app saved (imu_recording_*.npz) again, for tags tag_cm wide."""
    data = np.load(path)
    ends = np.cumsum(data["corner_counts"])[:-1]
    detections = [
        (t, Detection(points, normalized, pose).scaled(tag_cm / 100))
        for t, points, normalized, pose in zip(
            data["image_times"],
            np.split(data["points"], ends),
            np.split(data["normalized"], ends),
            data["poses"],
        )
    ]
    gyro, accel, matrix = data["gyro"], data["accel"], data["camera_matrix"]
    # As Intrinsics.accelerometer.
    accel_values = (accel[:, 1:] - data["offset"]) * data["scale"]
    return calibrate(
        detections,
        (matrix[0, 0], matrix[1, 1]),
        gyro[:, 0],
        gyro[:, 1:],
        accel[:, 0],
        accel_values,
    )


if __name__ == "__main__":
    # python3 -m utils.camera_imu: self-check on a simulated recording.
    # python3 -m utils.camera_imu <imu_recording_*.npz> <tag cm>: solve a saved recording again.
    import logging
    import sys
    import time

    from utils.aprilgrid import corner_points

    logging.basicConfig(level=logging.INFO)
    if len(sys.argv) == 3:
        saved = _solve_saved(sys.argv[1], float(sys.argv[2]))
        logging.info(
            "rotation\n%s\ntranslation cm %s", saved.rotation, 100 * saved.translation
        )
        logging.info(
            "time shift %.2f ms, %.3f px over %d images",
            1e3 * saved.time_shift,
            saved.reprojection_px,
            saved.images,
        )
        sys.exit()

    rng = np.random.default_rng(1)
    true_rotation = Rotation.from_euler("xyz", [12, -7, 95], degrees=True).as_matrix()
    true_translation = np.array([0.031, -0.012, 0.048])
    true_shift, gyro_bias, accel_bias = (
        0.004,
        np.array([0.01, -0.02, 0.005]),
        np.array([0.1, -0.05, 0.08]),
    )
    gravity = np.array([0.0, -GRAVITY, 0.0])  # target on a vertical monitor, y up
    points = corner_points(0.035).reshape(-1, 3)
    centre = points.mean(0)
    seconds, frequencies = 25.0, rng.uniform(0.2, 0.9, (2, 3))
    phases = rng.uniform(0, 2 * np.pi, (2, 3))

    def camera_pose(t):
        """Camera to world at times t: about 0.6 m in front of the target, tilting and shifting."""
        t = np.atleast_1d(t)[:, None]
        tilt = 0.45 * np.sin(2 * np.pi * frequencies[0] * t + phases[0])
        shift = 0.12 * np.sin(2 * np.pi * frequencies[1] * t + phases[1])
        facing = np.diag([1.0, -1.0, -1.0])  # camera looks at the front of the target
        return _exp(tilt) @ facing, centre + np.array([0, 0, 0.6]) + shift

    def body_pose(t):
        r_wc, p_c = camera_pose(t)
        return r_wc @ true_rotation, p_c + np.einsum(
            "nij,j->ni", r_wc, true_translation
        )

    imu_t = np.arange(0, seconds, 1 / 200)
    h = 1e-4
    r_minus, p_minus = body_pose(imu_t - h)
    r_body, p_body = body_pose(imu_t)
    r_plus, p_plus = body_pose(imu_t + h)
    rates = Rotation.from_matrix(np.swapaxes(r_minus, 1, 2) @ r_plus).as_rotvec() / (
        2 * h
    )
    acceleration = (p_plus - 2 * p_body + p_minus) / h**2
    gyro = rates + gyro_bias + rng.normal(0, 0.007, rates.shape)
    accel = (
        np.einsum("nji,nj->ni", r_body, acceleration - gravity)
        + accel_bias
        + rng.normal(0, 0.02, rates.shape)
    )

    detections = []
    focal = (800.0, 800.0)
    for t_camera in np.arange(0.3, seconds - 0.3, 1 / 20):
        r_wc, p_c = camera_pose(t_camera + true_shift)
        in_camera = (points - p_c[0]) @ r_wc[0]
        seen = in_camera[:, :2] / in_camera[:, 2:]
        seen += rng.normal(0, 0.2 / focal[0], seen.shape)  # 0.2 px corner noise
        pose = np.eye(4)
        pose[:3, :3], pose[:3, 3] = r_wc[0].T, -r_wc[0].T @ p_c[0]
        detections.append((t_camera, Detection(points, seen, pose)))

    start = time.time()
    result = calibrate(detections, focal, imu_t, gyro, imu_t, accel)
    angle = np.degrees(
        Rotation.from_matrix(result.rotation @ true_rotation.T).magnitude()
    )
    errors = {
        "rotation deg": angle,
        "translation mm": 1e3 * np.linalg.norm(result.translation - true_translation),
        "time shift ms": 1e3 * abs(result.time_shift - true_shift),
        "gyro bias": np.linalg.norm(result.gyro_bias - gyro_bias),
        "accel bias": np.linalg.norm(result.accel_bias - accel_bias),
        "reprojection px": result.reprojection_px,
        "seconds": time.time() - start,
    }
    logging.info(
        "camera-IMU self-check: %s", {k: round(float(v), 4) for k, v in errors.items()}
    )
    assert (
        angle < 0.05 and errors["translation mm"] < 2 and errors["time shift ms"] < 0.5
    ), errors
    assert (
        np.linalg.norm(result.gravity_in_target - gravity) < 0.05
    ), result.gravity_in_target
    logging.info("camera-IMU self-check passed")
