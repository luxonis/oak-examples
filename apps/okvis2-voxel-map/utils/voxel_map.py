"""Sparse voxel occupancy map built from point clouds with known sensor positions (numpy only).

Every voxel that was ever hit holds a log-odds value. A scan raises the voxels its points fall in and, with
carving on, lowers the known voxels that its rays pass through on the way to those points, so single noisy
points and things that moved away disappear again. A voxel is occupied from L_OCC up (two hits) and is
forgotten when it falls to L_MIN. Free space itself is not stored.
"""

import threading

import numpy as np

L_HIT, L_MISS, L_MIN, L_MAX, L_OCC = 0.85, -0.4, -2.0, 3.5, 1.2
OFF = 1 << 20  # voxel indices are packed as 21 bits per axis
INDEX_LIMIT = OFF - 1
MAX_RAYS = 4000  # rays carved per scan

NEIGHBOURS = np.array(
    [[i, j, k] for i in (-1, 0, 1) for j in (-1, 0, 1) for k in (-1, 0, 1)]
)


def pack(ijk):
    ijk = np.asarray(ijk, np.int64) + OFF
    return (ijk[..., 0] << 42) | (ijk[..., 1] << 21) | ijk[..., 2]


def unpack(keys):
    keys = np.asarray(keys, np.int64)
    return (
        np.stack([keys >> 42, (keys >> 21) & (2 * OFF - 1), keys & (2 * OFF - 1)], -1)
        - OFF
    )


class VoxelMap:
    def __init__(
        self,
        size=0.1,
        carve=True,
        min_points=1,
        near=0.0,
        max_voxels=1_500_000,
        depth_noise=0.0,
    ):
        """size: voxel edge [m]. min_points: points of one scan a voxel needs to count as hit.
        near: hits from further away than this [m] count less, by (near / distance)^2, as stereo depth gets
        worse with the square of the distance; 0 = all hits count the same.
        depth_noise: depth error per squared metre of distance [1/m] (stereo: disparity error / (focal length x
        baseline)); rays stop that much further before their end point when clearing free space."""
        self.lock = threading.Lock()
        self.size = float(size)
        self.carve = bool(carve)
        self.min_points = int(min_points)
        self.near = float(near)
        self.depth_noise = float(depth_noise)
        self.max_voxels = int(max_voxels)
        self.reset()

    def reset(self):
        with self.lock:
            self.rev = 0
            self.keys = np.empty(0, np.int64)  # sorted
            self.logodds = np.empty(0, np.float32)
            self.occ = np.empty(0, bool)
            self.n_occupied = 0
            self.full = False  # max_voxels reached: new voxels are not added

    def _find(self, keys):
        """Indices of keys in the map and a mask of those that are in it."""
        if not len(self.keys):
            return np.zeros(len(keys), np.int64), np.zeros(len(keys), bool)
        idx = np.minimum(np.searchsorted(self.keys, keys), len(self.keys) - 1)
        return idx, self.keys[idx] == keys

    def _ray_voxels(self, origin, ends):
        """Indices of known voxels crossed by the rays origin -> ends, stopping short of each end."""
        if len(ends) > MAX_RAYS:
            ends = ends[
                np.random.default_rng(self.rev).choice(
                    len(ends), MAX_RAYS, replace=False
                )
            ]
        d = (ends - origin).astype(np.float32)
        dist = np.maximum(np.linalg.norm(d, axis=1), 1e-6)
        steps = np.arange(
            1, int(dist.max() / self.size) + 1, dtype=np.float32
        ) * np.float32(self.size)
        if not len(steps):
            return np.empty(0, np.int64)
        keep = (
            steps[None, :]
            < (dist - 1.5 * self.size - 2.0 * self.depth_noise * dist**2)[:, None]
        )
        samples = (
            origin.astype(np.float32)
            + (d / dist[:, None])[:, None, :] * steps[None, :, None]
        )
        keys = pack(np.floor(samples[keep] / self.size))
        idx, found = self._find(keys)
        return np.unique(idx[found])

    def integrate(self, points, origin):
        """points: (N, 3) in the map frame [m], origin: the sensor position they were seen from.
        Returns the number of voxels hit."""
        points = np.asarray(points, np.float64).reshape(-1, 3)
        origin = np.asarray(origin, np.float64)
        ijk = np.floor(points / self.size).astype(np.int64)
        ijk = ijk[(np.abs(ijk) < INDEX_LIMIT).all(axis=1)]
        hit, counts = np.unique(pack(ijk), return_counts=True)
        hit = hit[counts >= self.min_points]
        if not len(hit):
            return 0
        with self.lock:
            idx, found = self._find(hit)
            touched = [idx[found]]
            if self.carve and len(self.keys):
                ends = (unpack(hit) + 0.5) * self.size
                crossed = self._ray_voxels(origin, ends)
                # A hit wins over a pass, and so do the neighbours of a hit: a ray that runs along a surface
                # (a floor seen at a shallow angle) must not clear the surface next to where it ends.
                around = np.unique(
                    pack((unpack(hit)[:, None, :] + NEIGHBOURS[None]).reshape(-1, 3))
                )
                near_idx, near_found = self._find(around)
                crossed = np.setdiff1d(
                    crossed, near_idx[near_found], assume_unique=True
                )
                self.logodds[crossed] += L_MISS
                touched.append(crossed)
            gain = np.full(len(hit), L_HIT, np.float32)
            if self.near > 0:
                far = np.linalg.norm((unpack(hit) + 0.5) * self.size - origin, axis=1)
                gain *= np.minimum(
                    1.0, (self.near / np.maximum(far, 1e-6)) ** 2
                ).astype(np.float32)
            self.logodds[idx[found]] = np.minimum(
                self.logodds[idx[found]] + gain[found], L_MAX
            )
            touched = np.concatenate(touched)
            before = self.occ[touched]
            after = self.logodds[touched] >= L_OCC
            self.occ[touched] = after
            self.n_occupied += int((after & ~before).sum()) - int(
                (before & ~after).sum()
            )

            dead = self.logodds <= L_MIN
            if dead.any():
                self.keys, self.logodds, self.occ = (
                    self.keys[~dead],
                    self.logodds[~dead],
                    self.occ[~dead],
                )
            new, gain = hit[~found], gain[~found]
            room = self.max_voxels - len(self.keys)
            self.full = len(new) > room
            if self.full:
                new, gain = new[: max(room, 0)], gain[: max(room, 0)]
            if len(new):  # a voxel is never occupied by its first hit (L_HIT < L_OCC)
                at = np.searchsorted(self.keys, new)
                self.keys = np.insert(self.keys, at, new)
                self.logodds = np.insert(self.logodds, at, gain)
                self.occ = np.insert(self.occ, at, False)
            self.rev += 1
            return len(hit)

    def occupied_keys(self):
        with self.lock:
            return self.keys[self.occ]

    def occupied_centres(self):
        """(N, 3) centres of the occupied voxels [m]."""
        return ((unpack(self.occupied_keys()) + 0.5) * self.size).astype(np.float32)

    def is_occupied(self, points):
        """For (N, 3) points [m]: whether each lies in an occupied voxel."""
        keys = pack(np.floor(np.asarray(points, np.float64).reshape(-1, 3) / self.size))
        with self.lock:
            if not len(self.keys):
                return np.zeros(len(keys), bool)
            idx, found = self._find(keys)
            return found & self.occ[idx]

    def counts(self):
        with self.lock:
            return {
                "rev": self.rev,
                "voxels": len(self.keys),
                "occupied": self.n_occupied,
                "size": self.size,
                "full": self.full,
            }

    def ply(self):
        """The occupied voxel centres as a binary PLY file."""
        xyz = self.occupied_centres()
        head = (
            "ply\nformat binary_little_endian 1.0\ncomment voxel size %g m\nelement vertex %d\n"
            "property float x\nproperty float y\nproperty float z\nend_header\n"
            % (self.size, len(xyz))
        )
        return head.encode() + xyz.astype("<f4").tobytes()
