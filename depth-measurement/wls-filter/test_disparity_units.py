import unittest

import depthai as dai
import numpy as np

from utils.disparity_units import get_disparity_scale
from utils.host_wls_filter import Filter


class DisparityUnitsTest(unittest.TestCase):
    def test_rvc4_one_meter_plane(self):
        config = dai.StereoDepthConfig()
        baseline_mm, focal_px = 75, 400
        right = np.full((64, 96), 128, dtype=np.uint8)
        wls = Filter(8000, 1.5)
        for extended, encoded in [(True, 1920), (False, 3840)]:
            config.setExtendedDisparity(extended)
            for subpixel in (False, True):
                with self.subTest(extended=extended, subpixel=subpixel):
                    config.setSubpixel(subpixel)
                    scale = get_disparity_scale(config, dai.Platform.RVC4)
                    disparity = np.full(right.shape, encoded, dtype=np.uint16)
                    _, depth = wls.filter(
                        disparity, right, baseline_mm * focal_px * scale
                    )
                    self.assertAlmostEqual(float(np.median(depth)), 1000, delta=1)
