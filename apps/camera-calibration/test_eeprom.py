import json
import tempfile
import threading
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import depthai as dai
import numpy as np

from utils.camera_calibration import CameraCalib, Rig
from utils.session import Session


class FlashCalibrationTest(unittest.TestCase):
    def setUp(self):
        stored = dai.CalibrationHandler()
        stored.setImuExtrinsics(
            dai.CameraBoardSocket.CAM_A,
            np.eye(3).tolist(),
            [1.0, 2.0, 3.0],
            [0.1, 0.2, 0.3],
        )
        data = stored.eepromToJson()
        data["imuCalibrationParams"]["accelerometer"][0][3] = 0.25
        data["imuCalibrationParams"]["gyroscope"][1][3] = -0.5
        data["imuCalibrationParams"]["noise"]["name"] = "BNO086"
        data["stereoUseSpecTranslation"] = True
        data["stereoEnableDistortionCorrection"] = False
        self.stored = dai.CalibrationHandler.fromJson(data)
        camera = CameraCalib(
            np.array([[480.0, 0, 320.0], [0, 480.0, 200.0], [0, 0, 1.0]]),
            np.zeros(5),
            "perspective",
            (640, 400),
        )
        self.rig = Rig({"CAM_A": camera}, {})
        self.board = {"cameras": {"CAM_A": {"hfov": 70}}}

    def save(self, overrides=None):
        session = Session.__new__(Session)
        session._args = SimpleNamespace(dry_run=False)
        session._lock = threading.Lock()
        session._device = Mock(spec=dai.Device)
        session._device.getDeviceId.return_value = "test"
        session._device.readCalibration2.return_value = self.stored
        session._refresh_device_calibration = Mock()

        def flash(handler):
            data = handler.eepromToJson()
            data.update(overrides or {})
            session._device.readCalibration2.return_value = dai.CalibrationHandler.fromJson(data)

        session._device.flashCalibration.side_effect = flash
        with tempfile.TemporaryDirectory() as output:
            session._out = Path(output)
            session._save_calibration(self.rig, self.board, ("", ""))
            session._device.flashCalibration.assert_called_once()
            backup = json.loads(Path(session._backup).read_text())
            payload = json.loads(Path(session._calib_path).read_text())
        return session, backup, payload

    def test_flash_updates_stereo_flags_and_preserves_imu(self):
        session, backup, payload = self.save()
        self.assertTrue(session._flashed, session._message)
        self.assertTrue(payload["cameraData"])
        self.assertFalse(payload["stereoUseSpecTranslation"])
        self.assertTrue(payload["stereoEnableDistortionCorrection"])
        for field in ("imuExtrinsics", "imuCalibrationParams"):
            self.assertEqual(payload[field], backup[field])

    def test_flash_rejects_mismatched_readback(self):
        empty = dai.CalibrationHandler().eepromToJson()
        for field, value in (
            ("stereoUseSpecTranslation", True),
            ("stereoEnableDistortionCorrection", False),
            ("imuExtrinsics", empty["imuExtrinsics"]),
            ("imuCalibrationParams", empty["imuCalibrationParams"]),
        ):
            with self.subTest(field=field):
                session, _, _ = self.save({field: value})
                self.assertFalse(session._flashed)
                self.assertIn(field, session._message)
