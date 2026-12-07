"""Offline tests of the voxel map, the pairing of clouds with SLAM poses and the placing of objects.

Run from the example directory: python -m unittest discover -s tests -t .
They need numpy only (no device, no depthai).
"""

import struct
import time
import unittest

import numpy as np

from utils.mapper import Mapper, bundle, interpolate, so3_exp, so3_log
from utils.objects import MIN_SIGHTINGS, ObjectMap
from utils.okvis_cfg import imu_from_calibration, imu_pose, rational_to_equidistant
from utils.voxel_map import VoxelMap, pack, unpack


def wall(x=2.0, n=20, size=0.1):
    """Points on the plane x = const, one per voxel, n x n voxels."""
    y, z = np.meshgrid(
        (np.arange(n) + 0.5 - n // 2) * size, (np.arange(n) + 0.5) * size
    )
    return np.stack([np.full(y.size, x + size / 2), y.ravel(), z.ravel()], axis=1)


class VoxelMapTests(unittest.TestCase):
    def test_pack_round_trip(self):
        ijk = np.array([[0, 0, 0], [-1, 2, -3], [30000, -30000, 123]])
        self.assertTrue((unpack(pack(ijk)) == ijk).all())

    def test_a_voxel_is_occupied_after_two_hits(self):
        m = VoxelMap(0.1)
        m.integrate(wall(), [0, 0, 1])
        self.assertEqual(m.counts()["occupied"], 0)
        m.integrate(wall(), [0, 0, 1])
        self.assertEqual(m.counts()["occupied"], 400)
        self.assertTrue(m.is_occupied([[2.05, 0.05, 1.05]])[0])
        self.assertFalse(m.is_occupied([[1.05, 0.05, 1.05]])[0])

    def test_rays_clear_what_is_no_longer_there(self):
        m = VoxelMap(0.1)
        ghost = wall(1.0, n=4) + [0, 0, 0.2]
        for _ in range(3):
            m.integrate(ghost, [0, 0, 0.3])
        self.assertEqual(m.counts()["occupied"], 16)
        for _ in range(14):  # the thing is gone: the rays now reach the wall behind it
            m.integrate(wall(2.0, n=30), [0, 0, 0.3])
        self.assertFalse(m.is_occupied(ghost).any())
        self.assertTrue(m.is_occupied(wall(2.0, n=30)).all())
        self.assertEqual(m.counts()["voxels"], 900)  # the cleared voxels are forgotten

    def test_without_carving_it_stays(self):
        m = VoxelMap(0.1, carve=False)
        ghost = wall(1.0, n=4) + [0, 0, 0.2]
        for _ in range(3):
            m.integrate(ghost, [0, 0, 0.3])
        for _ in range(14):
            m.integrate(wall(2.0, n=30), [0, 0, 0.3])
        self.assertTrue(m.is_occupied(ghost).all())

    def test_far_hits_count_less(self):
        m = VoxelMap(0.1, near=1.0)
        for _ in range(2):
            m.integrate(wall(1.0, n=2), [0, 0, 0.1])
            m.integrate(wall(4.0, n=2) + [0, 3, 0], [0, 3, 0.1])
        self.assertTrue(m.is_occupied(wall(1.0, n=2)).all())
        self.assertFalse(m.is_occupied(wall(4.0, n=2) + [0, 3, 0]).any())

    def test_the_map_stops_growing_at_its_limit(self):
        m = VoxelMap(0.1, max_voxels=100)
        m.integrate(wall(), [0, 0, 1])
        self.assertEqual((m.counts()["voxels"], m.counts()["full"]), (100, True))

    def test_reset_empties_the_map(self):
        m = VoxelMap(0.1)
        for _ in range(2):
            m.integrate(wall(), [0, 0, 1])
        m.reset()
        self.assertEqual((m.counts()["voxels"], len(m.occupied_centres())), (0, 0))

    def test_ply(self):
        m = VoxelMap(0.1)
        for _ in range(2):
            m.integrate(wall(n=3), [0, 0, 1])
        head, _, body = m.ply().partition(b"end_header\n")
        self.assertIn(b"element vertex 9", head)
        self.assertEqual(len(body), 9 * 12)
        self.assertAlmostEqual(struct.unpack_from("<3f", body)[0], 2.05, places=5)


class GeometryTests(unittest.TestCase):
    def test_rotation_interpolation(self):
        w = np.array([0.3, -0.5, 0.8])
        R = so3_exp(w)
        self.assertTrue(np.allclose(R @ R.T, np.eye(3)) and np.allclose(so3_log(R), w))
        a = (0, np.zeros(3), np.eye(3), 0)
        b = (100, np.array([1.0, 0, 0]), R, 0)
        p, Rm = interpolate(a, b, 25)
        self.assertTrue(
            np.allclose(p, [0.25, 0, 0]) and np.allclose(Rm, so3_exp(0.25 * w))
        )

    def test_bundle_keeps_the_median_point_of_a_direction(self):
        rng = np.random.default_rng(0)
        direction = np.array([0.2, -0.1, 1.0]) / np.linalg.norm([0.2, -0.1, 1.0])
        ranges = np.concatenate(
            [rng.normal(3.0, 0.05, 40), [0.5, 7.0]]
        )  # one surface, two wrong points
        pts = direction * ranges[:, None] + rng.normal(0, 1e-4, (42, 3))
        lone = np.array([[2.0, 2.0, 1.0]])
        out = bundle(np.concatenate([pts, lone]), 1.0)
        self.assertEqual(len(out), 1)  # the lone point's cell has one point only
        self.assertAlmostEqual(float(np.linalg.norm(out[0])), 3.0, delta=0.03)

    def test_a_wide_lens_is_refitted_as_equidistant(self):
        # an equidistant lens written in the rational model: r = theta, fitted by k1..k6 near the axis
        K = [[200.0, 0, 160], [0, 200.0, 100], [0, 0, 1]]
        theta = np.linspace(1e-3, np.radians(60), 400)
        r2 = np.tan(theta) ** 2
        A = np.stack(
            [np.tan(theta) * r2, np.tan(theta) * r2**2, np.tan(theta) * r2**3], 1
        )
        k1, k2, k3 = np.linalg.lstsq(A, theta - np.tan(theta), rcond=None)[0]
        k, err, fov = rational_to_equidistant([k1, k2, 0, 0, k3, 0, 0, 0], K, 320, 200)
        self.assertLess(err, 0.2)
        self.assertGreater(fov, 30)


class Calibration:
    """The parts of dai.CalibrationHandler the config builder reads."""

    def __init__(self, imu=True):
        self.imu = imu

    def eepromToJson(self):
        return {"imuExtrinsics": {"toCameraSocket": 1 if self.imu else -1}}

    def getImuToCameraExtrinsics(self, socket):
        t = np.eye(4)
        t[:3, 3] = [100, 20, -30]  # cm
        return t


class ImuPoseTests(unittest.TestCase):
    def test_camera_pose_in_imu_frame_uses_inverse_and_meters(self):
        t = imu_from_calibration(Calibration(), None)
        np.testing.assert_allclose(t[:3, 3], [-1, -0.2, 0.3])
        np.testing.assert_allclose(t[:3, :3], np.eye(3))

    def test_without_imu_extrinsics_the_slam_runs_vision_only(self):
        T, why = imu_pose(Calibration(imu=False), None, "auto")
        self.assertIsNone(T)
        self.assertIn("no camera-to-IMU transform", why)
        T, _ = imu_pose(Calibration(imu=False), None, "assume-aligned")
        np.testing.assert_allclose(T, np.eye(4))
        T, _ = imu_pose(Calibration(), None, "off")
        self.assertIsNone(T)


def patch(depth=2.0):
    """A patch straight ahead of the camera at this depth (camera frame: x right, y down, z forward)."""
    x, y = np.meshgrid(
        (np.arange(6) + 0.5) * 0.1 - 0.3, (np.arange(6) + 0.5) * 0.1 - 0.3
    )
    return np.stack([x.ravel(), y.ravel(), np.full(x.size, depth + 0.05)], 1).astype(
        np.float32
    )


class MapperTests(unittest.TestCase):
    def setUp(self):
        self.m = Mapper(size=0.1, max_range=4.0)
        T = np.eye(4)
        T[:3, :3] = [[0, 0, 1], [-1, 0, 0], [0, -1, 0]]  # camera z forward = sensor x
        self.m.set_cloud_frame(T)
        self.m.cell_deg = 0.0  # the clouds here have one point per voxel

    def test_a_cloud_waits_for_its_pose_and_lands_where_the_sensor_was(self):
        for t in (1.0, 1.2):
            self.m.add_cloud(int(t * 1e9), patch())
        self.m.drain()
        self.assertEqual(self.m.state()["pending"], 2)  # no pose yet
        turn = so3_exp(
            np.array([0, 0, np.pi / 2])
        )  # the sensor moves along x, turned to face +y
        for t in (0.9, 1.1, 1.3):
            self.m.on_pose(int(t * 1e9), [5.0 + 10.0 * (t - 0.9), 0.0, 1.0], turn, 0)
        self.m.drain()
        st = self.m.state()
        self.assertEqual(
            (st["n"]["clouds"], st["occupied"]), (2, 0)
        )  # one hit each so far
        for t in (1.0, 1.2):
            self.m.add_cloud(int(t * 1e9), patch())
        self.m.drain()
        self.assertEqual(self.m.state()["occupied"], 72)
        # sensor at x = 6 and x = 8, looking along +y: the patches are 2 m ahead, around z = 1
        self.assertTrue(
            self.m.map.is_occupied(
                [[6.05, 2.05, 1.05], [8.05, 2.05, 0.95], [5.75, 2.05, 1.25]]
            ).all()
        )
        self.assertFalse(
            self.m.map.is_occupied([[7.05, 2.05, 1.05], [6.05, 1.05, 1.05]]).any()
        )
        np.testing.assert_allclose(self.m.trajectory()[0], [5.0, 0.0, 1.0])

    def test_clouds_are_not_used_while_tracking_is_lost_or_across_a_gap(self):
        self.m.on_pose(int(1.0e9), [0, 0, 0], np.eye(3), 0)
        self.m.on_pose(int(1.1e9), [0, 0, 0], np.eye(3), 2)  # lost
        self.m.on_pose(int(1.2e9), [0, 0, 0], np.eye(3), 0)
        self.m.on_pose(int(2.2e9), [0, 0, 0], np.eye(3), 0)  # a second without poses
        self.m.on_pose(int(2.3e9), [0, 0, 0], np.eye(3), 0)
        for t in (0.5, 1.05, 1.7, 2.25):
            self.m.add_cloud(int(t * 1e9), patch())
        self.m.drain()
        self.assertEqual(
            self.m.state()["n"], {"clouds": 1, "no_pose": 2, "lost": 1, "queue": 0}
        )

    def test_the_worker_thread_adds_clouds_as_poses_arrive(self):
        self.m.start()
        try:
            self.m.on_pose(int(1.0e9), [0, 0, 0], np.eye(3), 0)
            self.m.add_cloud(int(1.05e9), patch())
            self.m.on_pose(int(1.1e9), [0, 0, 0], np.eye(3), 0)
            deadline = time.monotonic() + 5
            while self.m.state()["n"]["clouds"] < 1 and time.monotonic() < deadline:
                time.sleep(0.01)
            self.assertEqual(self.m.state()["n"]["clouds"], 1)
        finally:
            self.m.stop()


class ObjectTests(unittest.TestCase):
    def setUp(self):
        self.mapper = Mapper()
        T_S_A = np.eye(4)
        T_S_A[:3, 3] = [
            0.0375,
            0.0,
            0.0,
        ]  # colour camera 3.75 cm to the right of the left camera
        self.objects = ObjectMap(T_S_A)
        turn = so3_exp(
            np.array([0, -np.pi / 2, 0])
        )  # the camera turned to look along -x
        for i in range(30):
            self.mapper.on_pose(int((1.0 + 0.1 * i) * 1e9), [1.0, 0.0, 2.0], turn, 0)

    def test_a_person_is_placed_in_the_world_after_enough_sightings(self):
        for i in range(MIN_SIGHTINGS):
            self.objects.add(int((1.05 + 0.1 * i) * 1e9), "person", (0.0, 0.2, 3.0))
            self.objects.update(self.mapper.pose_at)
            placed = self.objects.confirmed()
            self.assertEqual(len(placed), 1 if i == MIN_SIGHTINGS - 1 else 0)
        label, p, n = placed[0]
        # 3 m ahead along -x of a camera at (1, 0, 2); its x axis (3.75 cm offset) now points along +z
        np.testing.assert_allclose(p, [1.0 - 3.0, 0.2, 2.0 + 0.0375], atol=1e-6)
        self.assertEqual((label, n), ("person", MIN_SIGHTINGS))

    def test_two_people_apart_stay_two_and_boxes_without_depth_are_skipped(self):
        for i in range(MIN_SIGHTINGS):
            t = int((1.05 + 0.1 * i) * 1e9)
            self.objects.add(t, "person", (0.0, 0.0, 3.0))
            self.objects.add(t, "person", (1.5, 0.0, 3.0))
            self.objects.add(t, "person", (0.0, 0.0, 0.0))  # no depth inside the box
        self.objects.update(self.mapper.pose_at)
        self.assertEqual(len(self.objects.confirmed()), 2)
        self.assertEqual(self.objects.state()["no_depth"], MIN_SIGHTINGS)

    def test_detections_wait_for_their_pose(self):
        self.objects.add(int(9.0e9), "person", (0.0, 0.0, 3.0))  # after the last pose
        self.objects.update(self.mapper.pose_at)
        self.assertEqual(len(self.objects.pending), 1)
        self.mapper.on_pose(int(9.5e9), [1.0, 0.0, 2.0], np.eye(3), 0)
        self.objects.update(self.mapper.pose_at)
        self.assertEqual(len(self.objects.pending), 0)
        self.assertEqual(
            self.objects.state()["no_pose"], 1
        )  # 6 s gap between the poses around it


if __name__ == "__main__":
    unittest.main()
