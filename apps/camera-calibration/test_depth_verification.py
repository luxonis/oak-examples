import unittest

import cv2
import numpy as np

from utils.camera_calibration import CameraCalib, Rig
from utils.depth_verification import DepthVerification


class DepthVerificationTest(unittest.TestCase):
    def test_depth_for_both_camera_orders_and_rejects_flat_images(self):
        camera = CameraCalib(
            np.array([[480.0, 0, 320.0], [0, 480.0, 200.0], [0, 0, 1.0]]),
            np.zeros(5),
            "perspective",
            (640, 400),
        )
        pixels = np.random.default_rng(42).integers(10, 245, (400, 640), dtype=np.uint8)
        left = cv2.GaussianBlur(pixels, (5, 5), 1.0)
        flat = np.zeros_like(left)
        roi = (0.3, 0.3, 0.7, 0.7)
        for shift in (24, -24):
            with self.subTest(disparity=shift):
                pose = np.eye(4)
                pose[0, 3] = -np.sign(shift) * 7.5
                rig = Rig(
                    {"CAM_B": camera, "CAM_C": camera},
                    {("CAM_B", "CAM_C"): pose},
                    (np.eye(3), np.eye(3)),
                )
                checker = DepthVerification(rig, "CAM_B", "CAM_C")
                measured = checker.preview((left, np.roll(left, -shift, axis=1)), roi)
                self.assertAlmostEqual(measured["medianCm"], 150.0, delta=0.1)
                self.assertGreater(measured["validFraction"], 0.95)
                empty = checker.preview((flat, flat), roi)
                self.assertIsNone(empty["medianCm"])
