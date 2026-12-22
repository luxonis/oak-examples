import unittest

import depthai as dai

from utils.board_config import board_from_device, prepare, problems


class BoardFromDeviceTest(unittest.TestCase):
    def test_keeps_stored_links_and_connects_only_separate_components(self):
        sockets = dai.CameraBoardSocket
        features = [dai.CameraFeatures() for _ in range(3)]
        for feature, socket in zip(features, (sockets.CAM_A, sockets.CAM_B, sockets.CAM_C)):
            feature.socket = socket
            feature.supportedTypes = [dai.CameraSensorType.MONO]

        identity = [[1, 0, 0], [0, 1, 0], [0, 0, 1]]
        baseline = [-7.5, 0, 0]
        for target in (sockets.CAM_A, sockets.CAM_D):
            with self.subTest(target=target):
                calibration = dai.CalibrationHandler()
                calibration.setFov(sockets.CAM_A, 70)
                calibration.setCameraExtrinsics(sockets.CAM_B, sockets.CAM_C, identity, baseline, baseline)
                calibration.setCameraExtrinsics(sockets.CAM_C, target, identity, [3.75, 0, 0], [3.75, 0, 0])

                board = prepare(board_from_device(features, calibration), features)
                self.assertEqual(problems(board), [])
                cameras = board["cameras"]
                self.assertNotIn("extrinsics", cameras["CAM_A"])
                self.assertEqual(cameras["CAM_B"]["extrinsics"]["to_cam"], "CAM_C")
                self.assertEqual(cameras["CAM_B"]["extrinsics"]["specTranslation"]["x"], -7.5)
                self.assertEqual(cameras["CAM_C"]["extrinsics"]["to_cam"], "CAM_A")
                self.assertEqual(
                    cameras["CAM_C"]["extrinsics"]["specTranslation"]["x"],
                    3.75 if target == sockets.CAM_A else 0,
                )

        board = prepare(board_from_device(features, dai.CalibrationHandler()), features)
        self.assertEqual(problems(board), [])
        self.assertNotIn("extrinsics", board["cameras"]["CAM_C"])
