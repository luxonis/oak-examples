"""Places detected objects in the SLAM map (numpy only).

Each detection comes with the 3D position the SpatialDetectionNetwork measured from the stereo depth inside
its box, in the colour camera frame. It waits until the SLAM pose for its timestamp is known, is moved into
the SLAM world frame and is merged with an object of the same label within MERGE_RADIUS_M. An object is
shown once it has been seen MIN_SIGHTINGS times; its position is the running mean of its sightings.
"""

import collections
import threading
import time

import numpy as np

MERGE_RADIUS_M = 0.6
MIN_SIGHTINGS = 3
MAX_PENDING = 200
POSE_WAIT_S = 3.0
MIN_DEPTH_M = 0.3


class PlacedObject:
    def __init__(self, label, p_W, t):
        self.label = label
        self.p = np.asarray(p_W, float)
        self.n = 1
        self.last_seen = t

    def add(self, p_W, t):
        self.n += 1
        self.p += (np.asarray(p_W, float) - self.p) / min(self.n, 20)
        self.last_seen = t


class ObjectMap:
    def __init__(self, T_S_A, max_range=6.0):
        """T_S_A: pose of the colour camera in the SLAM sensor frame (4x4, metres)."""
        self.T_S_A = np.asarray(T_S_A, float)
        self.max_range = float(max_range)
        self.lock = threading.Lock()
        self.pending = collections.deque(
            maxlen=MAX_PENDING
        )  # (t_ns, arrival, label, xyz_A)
        self.objects = []
        self.n = {"detections": 0, "placed": 0, "no_pose": 0, "no_depth": 0}

    def add(self, t_ns, label, xyz_A_m):
        """A detection at time t_ns with its position in the colour camera frame [m] (x right, y down, z forward)."""
        xyz = np.asarray(xyz_A_m, float)
        with self.lock:
            self.n["detections"] += 1
            if not np.isfinite(xyz).all() or not (
                MIN_DEPTH_M < xyz[2] < self.max_range
            ):
                self.n["no_depth"] += 1  # no valid depth inside the box
                return
            self.pending.append((int(t_ns), time.monotonic(), label, xyz))

    def update(self, pose_at):
        """Place the detections whose pose is known. pose_at(t_ns) -> (state, p_WS, R_WS) as Mapper.pose_at."""
        with self.lock:
            while self.pending:
                t_ns, arrived, label, xyz = self.pending[0]
                state, p_WS, R_WS = pose_at(t_ns)
                if state == "wait" and time.monotonic() - arrived < POSE_WAIT_S:
                    return
                self.pending.popleft()
                if state != "ok":
                    self.n["no_pose"] += 1
                    continue
                p_S = self.T_S_A[:3, :3] @ xyz + self.T_S_A[:3, 3]
                self._merge(label, R_WS @ p_S + p_WS, t_ns)

    def _merge(self, label, p_W, t_ns):
        self.n["placed"] += 1
        best, best_d = None, MERGE_RADIUS_M
        for obj in self.objects:
            d = float(np.linalg.norm(obj.p - p_W))
            if obj.label == label and d < best_d:
                best, best_d = obj, d
        if best is None:
            self.objects.append(PlacedObject(label, p_W, t_ns))
        else:
            best.add(p_W, t_ns)

    def clear(self):
        """Forget the placed objects and the detections waiting for a pose (a new SLAM world frame)."""
        with self.lock:
            self.objects = []
            self.pending.clear()

    def confirmed(self):
        """[(label, position [m], sightings)] of the objects seen at least MIN_SIGHTINGS times."""
        with self.lock:
            return [
                (o.label, o.p.copy(), o.n) for o in self.objects if o.n >= MIN_SIGHTINGS
            ]

    def state(self):
        with self.lock:
            return dict(self.n, objects=sum(o.n >= MIN_SIGHTINGS for o in self.objects))
