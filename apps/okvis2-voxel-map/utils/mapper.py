"""Pairs depth point clouds with SLAM poses and builds the voxel map (numpy only).

SLAM poses and clouds arrive on their own schedules. A cloud waits until the SLAM has reached its timestamp,
gets the pose interpolated between the two nearest ones, is thinned to one point per viewing direction
(bundle()), moved into the SLAM world frame and added to the map (VoxelMap). The same pose lookup places
detected objects (objects.py).
"""

import bisect
import collections
import threading
import time

import numpy as np

from .voxel_map import VoxelMap

MIN_RANGE_M = 0.3
MAX_POINTS = (
    250_000  # points of one cloud that are looked at (a random subset above that)
)
MAX_PENDING = 30  # clouds waiting for their SLAM pose
POSE_WAIT_S = 3.0  # a cloud without a pose after this long is dropped
MAX_POSE_GAP_S = 0.5
TRACK_STEP_M = 0.02  # the trajectory keeps a position each time the sensor moved this far  # no interpolation across a longer gap between SLAM poses
FULL_WEIGHT_RANGE = (
    0.5  # of the max range: hits from further away count less (VoxelMap near)
)
LOST = 2  # OKVIS tracking quality: 0 good, 1 marginal, 2 lost


def bundle(points, cell_deg):
    """One point per viewing direction: of the points (N, 3) that fall into the same cell of cell_deg x cell_deg
    degrees as seen from the origin, the one at the median distance. Cells with a single point are dropped.
    Depth noise and single wrong pixels of a stereo depth image are reduced this way before the map sees them."""
    r = np.linalg.norm(points, axis=1)
    cell = np.radians(cell_deg)
    azimuth = np.floor(np.arctan2(points[:, 0], points[:, 2]) / cell).astype(np.int64)
    elevation = np.floor(
        np.arcsin(np.clip(points[:, 1] / np.maximum(r, 1e-9), -1, 1)) / cell
    ).astype(np.int64)
    key = (azimuth + 4096) * 8192 + elevation + 4096
    order = np.lexsort((r, key))
    start = np.flatnonzero(np.diff(key[order], prepend=-1))
    count = np.diff(np.append(start, len(order)))
    return points[order[(start + count // 2)[count >= 2]]]


def so3_log(R):
    angle = np.arccos(np.clip((np.trace(R) - 1) / 2, -1.0, 1.0))
    if angle < 1e-9:
        return np.zeros(3)
    return (
        angle
        / (2 * np.sin(angle))
        * np.array([R[2, 1] - R[1, 2], R[0, 2] - R[2, 0], R[1, 0] - R[0, 1]])
    )


def so3_exp(w):
    angle = np.linalg.norm(w)
    if angle < 1e-9:
        return np.eye(3)
    k = w / angle
    K = np.array([[0, -k[2], k[1]], [k[2], 0, -k[0]], [-k[1], k[0], 0]])
    return np.eye(3) + np.sin(angle) * K + (1 - np.cos(angle)) * K @ K


def interpolate(a, b, t_ns):
    """Pose (p, R) at t_ns between the poses a and b, each (t_ns, p, R, ...)."""
    s = 0.0 if b[0] == a[0] else (t_ns - a[0]) / (b[0] - a[0])
    return a[1] + s * (b[1] - a[1]), a[2] @ so3_exp(s * so3_log(a[2].T @ b[2]))


class Mapper:
    """Takes SLAM poses and point clouds as they arrive and builds the voxel map in its own thread."""

    def __init__(self, size=0.1, max_range=4.0, carve=True, depth_noise=0.0):
        self.max_range = float(max_range)
        self.map = VoxelMap(
            size,
            carve,
            near=self.max_range * FULL_WEIGHT_RANGE,
            depth_noise=depth_noise,
        )
        # direction cells a little smaller than a voxel at the far end of the range
        self.cell_deg = float(
            np.clip(np.degrees(size / self.max_range) * 0.7, 0.4, 2.0)
        )
        self.lock = threading.Lock()  # poses, clouds, counters
        self.working = threading.Lock()  # held while a cloud is added to the map
        self.T_S_C = np.eye(4)  # frame of the clouds in the SLAM sensor frame
        self.poses = collections.deque(maxlen=900)  # (t_ns, p_WS, R_WS, quality)
        self.track = []  # positions of the sensor, one every TRACK_STEP_M
        self.clouds = collections.deque()  # (t_ns, arrival time, points)
        self.n = {"clouds": 0, "no_pose": 0, "lost": 0, "queue": 0}
        self.recent = collections.deque(maxlen=50)  # times clouds went into the map
        self.last = {"points": 0, "hit": 0, "ms": 0.0}
        self.wake = threading.Event()
        self._stop = threading.Event()
        self._thread = None

    def set_cloud_frame(self, T_S_C):
        """Pose of the depth camera in the SLAM sensor frame (4x4, metres)."""
        self.T_S_C = np.asarray(T_S_C, float)

    def start(self):
        self._thread = threading.Thread(target=self._work, daemon=True)
        self._thread.start()

    def stop(self):
        self._stop.set()
        self.wake.set()

    def clear(self):
        """Forget the map, the poses, the trajectory and the clouds waiting for a pose (a new SLAM world frame)."""
        with self.working:
            with self.lock:
                self.poses.clear()
                self.track = []
                self.clouds.clear()
            self.map.reset()

    def on_pose(self, t_ns, p, R, quality=0):
        with self.lock:
            if self.poses and t_ns <= self.poses[-1][0]:
                return
            p = np.asarray(p, float)
            self.poses.append((int(t_ns), p, np.asarray(R, float), int(quality)))
            if quality < LOST and (
                not self.track or np.linalg.norm(p - self.track[-1]) >= TRACK_STEP_M
            ):
                self.track.append(p)
        self.wake.set()

    def pose_at(self, t_ns):
        """The sensor pose at a time: ("ok", p_WS, R_WS); ("wait", None, None) while the SLAM has not reached
        that time; ("none", None, None) when there is no usable pose for it (older than the poses kept,
        tracking lost, a gap between the poses)."""
        with self.lock:
            return self._lookup(t_ns)

    def _lookup(self, t_ns):
        if not self.poses or t_ns > self.poses[-1][0]:
            return "wait", None, None
        if t_ns < self.poses[0][0]:
            return "none", None, None
        i = bisect.bisect_left([p[0] for p in self.poses], t_ns)
        a, b = self.poses[max(i - 1, 0)], self.poses[i]
        if max(a[3], b[3]) >= LOST:
            return "lost", None, None
        if b[0] - a[0] > MAX_POSE_GAP_S * 1e9:
            return "none", None, None
        return ("ok",) + interpolate(a, b, t_ns)

    def add_cloud(self, t_ns, points):
        """points: (N, 3) [m] in the depth camera frame (x right, y down, z forward)."""
        with self.lock:
            if len(self.clouds) >= MAX_PENDING:
                self.clouds.popleft()
                self.n["queue"] += 1
            self.clouds.append((int(t_ns), time.monotonic(), points))
        self.wake.set()

    def _next(self):
        """The oldest cloud whose pose is known, as (points, p_WS, R_WS), or None when there is none yet."""
        with self.lock:
            while self.clouds:
                t_ns, arrived, points = self.clouds[0]
                state, p, R = self._lookup(t_ns)
                if state == "wait" and time.monotonic() - arrived < POSE_WAIT_S:
                    return None
                self.clouds.popleft()
                if state == "ok":
                    return points, p, R
                self.n["lost" if state == "lost" else "no_pose"] += 1
        return None

    def drain(self):
        """Add every cloud whose pose is known to the map, now."""
        while True:
            with self.working:
                job = self._next()
                if job is None:
                    return
                self._integrate(*job)

    def _work(self):
        while not self._stop.is_set():
            self.wake.wait(0.2)
            self.wake.clear()
            self.drain()

    def _integrate(self, points, p_WS, R_WS):
        t0 = time.monotonic()
        points = np.asarray(points, np.float32).reshape(-1, 3)
        if (
            len(points) > MAX_POINTS
        ):  # a random subset: a fixed stride would pick whole image columns
            points = points[
                np.random.default_rng(len(points)).choice(
                    len(points), MAX_POINTS, replace=False
                )
            ]
        r = np.linalg.norm(points, axis=1)
        points = points[
            np.isfinite(r) & (r > MIN_RANGE_M) & (r < self.max_range)
        ].astype(np.float64)
        if self.cell_deg and len(points):
            points = bundle(points, self.cell_deg)
        R_WC = R_WS @ self.T_S_C[:3, :3]
        origin = R_WS @ self.T_S_C[:3, 3] + p_WS
        world = points @ R_WC.T + origin
        hit = self.map.integrate(world, origin) if len(points) else 0
        with self.lock:
            self.n["clouds"] += 1
            self.recent.append(time.monotonic())
            self.last = {
                "points": len(points),
                "hit": hit,
                "ms": round((time.monotonic() - t0) * 1000, 1),
            }

    def position(self):
        """Latest SLAM position [m], or zeros before the first pose."""
        with self.lock:
            return self.poses[-1][1].copy() if self.poses else np.zeros(3)

    def trajectory(self):
        """(N, 3) positions of the SLAM sensor frame [m], oldest first."""
        with self.lock:
            if not self.track:
                return np.empty((0, 3), np.float32)
            return np.array(self.track, np.float32)

    def state(self):
        counts = self.map.counts()
        with self.lock:
            now = time.monotonic()
            rate = len([t for t in self.recent if now - t < 5.0]) / 5.0
            return dict(
                counts,
                pending=len(self.clouds),
                cloud_fps=round(rate, 1),
                n=dict(self.n),
                last=dict(self.last),
                quality=self.poses[-1][3] if self.poses else None,
            )
