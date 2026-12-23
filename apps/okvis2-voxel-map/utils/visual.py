"""Builds the Visualizer messages: the map as one coloured point cloud and a status overlay."""

import numpy as np
import depthai as dai

VOXEL_LOW = np.array([40, 90, 200], np.float32)  # colour of the lowest voxels
VOXEL_HIGH = np.array([230, 230, 230], np.float32)  # colour of the highest voxels
TRAJECTORY = np.array([0, 220, 255, 255], np.uint8)
OBJECT = np.array([255, 40, 40, 255], np.uint8)
MAX_MAP_POINTS = 300_000


def _height_colours(points, up):
    """Colour voxels by their height along `up`, using the 5th to 95th percentile of the heights."""
    h = points @ up
    lo, hi = np.percentile(h, [5, 95]) if len(h) else (0.0, 1.0)
    s = np.clip((h - lo) / max(hi - lo, 1e-3), 0, 1)[:, None]
    rgb = VOXEL_LOW * (1 - s) + VOXEL_HIGH * s
    return np.concatenate([rgb, np.full((len(points), 1), 255)], axis=1).astype(
        np.uint8
    )


def _polyline(points, step):
    """Points every `step` metres along the polyline through `points`."""
    if len(points) < 2:
        return points
    out = [points[:1]]
    for a, b in zip(points[:-1], points[1:]):
        n = max(int(np.linalg.norm(b - a) / step), 1)
        out.append(a + (b - a) * (np.arange(1, n + 1)[:, None] / n))
    return np.concatenate(out).astype(np.float32)


def _marker(centre, size):
    """A filled box of points marking an object, standing on its centre's level."""
    g = np.linspace(-0.5, 0.5, 6) * size
    x, y, z = np.meshgrid(g, g, g * 2.5)
    return (np.stack([x.ravel(), y.ravel(), z.ravel()], axis=1) + centre).astype(
        np.float32
    )


def map_cloud(voxels, voxel_size, trajectory, objects, up, timestamp):
    """voxels, trajectory: (N, 3) [m] in the SLAM world frame; objects: [(label, position, sightings)].
    up: unit vector of 'up' in the world frame (for colouring). Returns a dai.PointCloudData in millimetres."""
    if len(voxels) > MAX_MAP_POINTS:
        voxels = voxels[
            np.random.default_rng(0).choice(len(voxels), MAX_MAP_POINTS, replace=False)
        ]
    parts = [(voxels, _height_colours(voxels, up))]
    track = _polyline(trajectory, voxel_size / 3)
    parts.append((track, np.tile(TRAJECTORY, (len(track), 1))))
    for _, position, _ in objects:
        box = _marker(position, 0.25)
        if (
            abs(up[2]) < 0.9
        ):  # vision-only SLAM: the world frame is the first camera, y down
            box = (box - position)[:, [0, 2, 1]] + position
        parts.append((box, np.tile(OBJECT, (len(box), 1))))
    xyz = np.concatenate([p for p, _ in parts]).astype(np.float32) * 1000.0
    rgba = np.concatenate([c for _, c in parts]).astype(np.uint8)
    cloud = dai.PointCloudData()
    if len(xyz):
        cloud.setPointsRGB(np.ascontiguousarray(xyz), np.ascontiguousarray(rgba))
    cloud.setTimestamp(timestamp)
    return cloud


def status_overlay(lines, reference):
    """Status text in the top left corner of the camera view."""
    annotation = dai.ImgAnnotation()
    for i, line in enumerate(lines):
        text = dai.TextAnnotation()
        text.position = dai.Point2f(0.01, 0.05 + 0.06 * i)
        text.text = line
        text.fontSize = 16
        text.textColor = dai.Color(1, 1, 1, 1)
        text.backgroundColor = dai.Color(0, 0, 0, 0.6)
        annotation.texts.append(text)
    msg = dai.ImgAnnotations()
    msg.annotations.append(annotation)
    msg.setTimestamp(reference.getTimestamp())
    msg.setSequenceNum(reference.getSequenceNum())
    msg.setTransformation(reference.getTransformation())
    return msg
