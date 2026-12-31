"""Focused tests for lazy SceneFrame decoding, bitmask filtering, and fast PointCloudData."""

import sys
from datetime import timedelta
from pathlib import Path
from unittest.mock import patch

import depthai as dai
import numpy as np
import pytest  # pyright: ignore[reportMissingImports]

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from depthai_pipeline.geometry import DEPTH_SIZE
from depthai_pipeline.rendering import (
    gather_points,
    point_cloud_from_array,
    point_validity_masks,
    read_scene,
)


def _reference_filter(points, depth_values):
    pts = np.array(points, dtype=np.float32, copy=True)
    valid = (depth_values > 0) & (depth_values < 65535) & np.isfinite(pts).all(axis=1)
    invalid = ~valid
    if invalid.any():
        pts[invalid] = 0
    valid_nonzero = valid & ((pts[:, 0] != 0) | (pts[:, 1] != 0) | (pts[:, 2] != 0))
    return pts, valid_nonzero, pts[valid_nonzero]


def _transformation(size, device_id="synthetic"):
    pose = dai.Extrinsics(
        np.eye(4).tolist(), dai.CameraBoardSocket.CAM_A, dai.LengthUnit.MILLIMETER
    )
    pose.toDeviceId = device_id
    return dai.ImgTransformation(
        size[0],
        size[1],
        [[500.0, 0.0, size[0] / 2.0], [0.0, 500.0, size[1] / 2.0], [0.0, 0.0, 1.0]],
        dai.CameraModel.Perspective,
        [],
        pose,
    )


def _stamp(message, seq=1):
    message.setSequenceNum(seq)
    message.setTimestamp(timedelta(seconds=seq))
    message.setTimestampDevice(timedelta(seconds=seq + 10))
    return message


def _make_scene_group(points, depth_array, seq=1):
    width, height = DEPTH_SIZE
    cloud = _stamp(dai.PointCloudData(), seq)
    cloud.setData(
        np.ascontiguousarray(points, dtype=np.float32).view(np.uint8).reshape(-1)
    )
    cloud.setWidth(width)
    cloud.setHeight(height)
    cloud.setTransformation(_transformation(DEPTH_SIZE))

    depth = _stamp(dai.ImgFrame(), seq)
    depth.setCvFrame(depth_array, dai.ImgFrame.Type.RAW16)
    depth.setTransformation(_transformation(DEPTH_SIZE))

    color = _stamp(dai.ImgFrame(), seq)
    color.setCvFrame(np.zeros((24, 32, 3), dtype=np.uint8), dai.ImgFrame.Type.BGR888i)
    color.setTransformation(_transformation((32, 24)))

    left = _stamp(dai.ImgFrame(), seq)
    left.setCvFrame(np.zeros((24, 32), dtype=np.uint8), dai.ImgFrame.Type.GRAY8)
    left.setTransformation(_transformation((32, 24)))

    right = _stamp(dai.ImgFrame(), seq)
    right.setCvFrame(np.zeros((24, 32), dtype=np.uint8), dai.ImgFrame.Type.GRAY8)
    right.setTransformation(_transformation((32, 24)))

    return {
        "pointCloud": cloud,
        "depth": depth,
        "color": color,
        "left": left,
        "right": right,
    }


def test_bitmask_filtering_matches_reference_on_all_edge_cases():
    edge_points = np.array(
        [
            [0.0, 0.0, 0.0],
            [-0.0, -0.0, -0.0],
            [-0.0, 0.0, -0.0],
            [-0.0, 1.5, 0.0],
            [1e-45, 0.0, 0.0],
            [-1e-45, 0.0, 0.0],
            [12.5, -34.25, 900.0],
            [np.nan, 1.0, 2.0],
            [1.0, np.inf, 2.0],
            [1.0, 2.0, -np.inf],
            [np.nan, np.inf, -np.inf],
            [np.finfo(np.float32).max, -np.finfo(np.float32).max, 0.0],
        ],
        dtype=np.float32,
    )
    depth_cases = np.array([0, 1, 2, 1000, 65534, 65535], dtype=np.uint16)

    # Cross-product every point edge case with every depth boundary value.
    points = np.tile(edge_points, (len(depth_cases), 1))
    depths = np.repeat(depth_cases, len(edge_points))

    ref_points, ref_mask, ref_valid = _reference_filter(points, depths)

    valid_finite, valid_nonzero = point_validity_masks(points, depths)
    gathered = gather_points(points, valid_nonzero)

    zeroed = points.copy()
    zeroed[~valid_finite] = 0

    np.testing.assert_array_equal(valid_nonzero, ref_mask)
    np.testing.assert_array_equal(gathered.view(np.uint32), ref_valid.view(np.uint32))
    np.testing.assert_array_equal(zeroed.view(np.uint32), ref_points.view(np.uint32))


def test_point_cloud_from_array_nonempty_and_empty():
    ref = _stamp(dai.PointCloudData(), seq=42)
    points = np.array([[1.0, -0.0, 900.5], [-12.25, 34.5, 1020.0]], dtype=np.float32)

    cloud = point_cloud_from_array(points, ref)
    assert not cloud.isOrganized()
    assert cloud.getSequenceNum() == 42
    got = cloud.getPoints()
    assert got.dtype == np.float32
    assert got.shape == (2, 3)
    np.testing.assert_array_equal(got.view(np.uint32), points.view(np.uint32))

    # Mutating source array after construction must not affect PointCloudData.
    points[:] = 0.0
    assert cloud.getPoints()[0, 0] == 1.0

    # Empty cloud (N == 0).
    empty = np.empty((0, 3), dtype=np.float32)
    empty_cloud = point_cloud_from_array(empty, ref)
    assert not empty_cloud.isOrganized()
    got_empty = empty_cloud.getPoints()
    assert got_empty.dtype == np.float32
    assert got_empty.shape == (0, 3)


def test_read_scene_is_lazy_and_matches_reference():
    n = DEPTH_SIZE[0] * DEPTH_SIZE[1]
    points = np.zeros((n, 3), dtype=np.float32)
    depth = np.zeros((DEPTH_SIZE[1], DEPTH_SIZE[0]), dtype=np.uint16)

    # Populate a mix of valid, zero, -0.0, NaN, Inf, depth=0, and depth=65535 rows.
    points[0] = [10.0, 20.0, 800.0]
    points[1] = [-0.0, -0.0, -0.0]
    points[2] = [-0.0, 5.0, 810.0]
    points[3] = [np.nan, 1.0, 820.0]
    points[4] = [1.0, np.inf, 830.0]
    points[5] = [1.0, 2.0, -np.inf]
    points[6] = [15.0, 25.0, 840.0]
    points[7] = [16.0, 26.0, 850.0]

    flat_depth = depth.reshape(-1)
    flat_depth[0] = 800
    flat_depth[1] = 800
    flat_depth[2] = 810
    flat_depth[3] = 820
    flat_depth[4] = 830
    flat_depth[5] = 830
    flat_depth[6] = 0
    flat_depth[7] = 65535

    group = _make_scene_group(points, depth, seq=7)
    original_raw_bytes = bytes(group["pointCloud"].getData())

    with (
        patch.object(
            dai.PointCloudData,
            "getPoints",
            side_effect=AssertionError("read_scene should not call getPoints eagerly"),
        ),
        patch.object(
            dai.ImgFrame,
            "getFrame",
            side_effect=AssertionError("read_scene should not call getFrame eagerly"),
        ),
    ):
        frame = read_scene(group, generation=1)

    assert "points" not in frame.__dict__
    assert "valid_mask" not in frame.__dict__
    assert "valid_points" not in frame.__dict__
    assert "filtered_cloud" not in frame.__dict__

    ref_points, ref_mask, ref_valid = _reference_filter(points, flat_depth)

    # Accessing valid_points must NOT trigger full zeroed `points` materialization.
    np.testing.assert_array_equal(
        frame.valid_points.view(np.uint32), ref_valid.view(np.uint32)
    )
    np.testing.assert_array_equal(frame.valid_mask, ref_mask)
    assert "points" not in frame.__dict__

    # Accessing points and filtered_cloud lazily produces exact zeroed rows
    # without mutating the underlying cloud buffer.
    np.testing.assert_array_equal(
        frame.points.view(np.uint32), ref_points.view(np.uint32)
    )
    np.testing.assert_array_equal(
        frame.filtered_cloud.getPoints().view(np.uint32), ref_points.view(np.uint32)
    )
    assert bytes(group["pointCloud"].getData()) == original_raw_bytes


def test_read_scene_rejects_wrong_sized_cloud_eagerly():
    bad_points = np.ones((100, 3), dtype=np.float32)
    depth = np.ones((DEPTH_SIZE[1], DEPTH_SIZE[0]), dtype=np.uint16)
    group = _make_scene_group(bad_points, depth, seq=9)
    with pytest.raises(RuntimeError, match="Expected an organized"):
        read_scene(group, generation=1)
