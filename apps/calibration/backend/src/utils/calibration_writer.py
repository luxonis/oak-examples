"""Flash calibration to the device EEPROM and verify what was written."""

import logging
import math

import depthai as dai

from .calibration_graph import link_errors, reconcile
from .device_profile import DeviceProfile

logger = logging.getLogger(__name__)

# Firmware rejects USER EEPROM writes that change board identity.
BOARD_INFO_KEYS = (
    "productName",
    "boardName",
    "boardRev",
    "boardConf",
    "hardwareConf",
    "batchName",
    "batchTime",
    "boardOptions",
    "boardCustom",
)
# A recalibration solves cameras only. Restoring a stored calibration also restores its IMU pose.
CAMERA_FIELDS = ("cameraData",)
RESTORE_FIELDS = ("cameraData", "imuExtrinsics")


class CalibrationWriteFailed(Exception):
    """The calibration could not be written, or did not read back as written."""


class CalibrationWriter:
    def __init__(self, device: dai.Device, profile: DeviceProfile) -> None:
        self._device = device
        self._profile = profile

    def flash(self, calibration: dict, fields: tuple[str, ...]):
        """Write `fields` of `calibration` over the current USER calibration. Returns the written JSON."""
        current = self._device.readCalibration().eepromToJson()
        prepared = self._prepare(current, calibration, fields)
        self._write(prepared)
        written = self._device.readCalibration().eepromToJson()
        if not _matches(_sorted_cameras(written), _sorted_cameras(prepared)):
            logger.error(
                "Calibration readback does not match. Restoring the previous calibration."
            )
            self._write(current)
            raise CalibrationWriteFailed(
                "The written calibration did not read back correctly. The previous calibration was restored."
            )
        return written

    def _prepare(self, current: dict, calibration: dict, fields: tuple[str, ...]):
        errors = link_errors(dai.CalibrationHandler.fromJson(calibration))
        if errors:
            raise CalibrationWriteFailed(" ".join(errors))
        prepared = dict(current)
        for field in fields:
            prepared[field] = calibration[field]
        if not current["cameraData"]:
            return prepared
        for key in BOARD_INFO_KEYS:
            prepared[key] = current[key]
        if self._profile.is_ffc:
            # Drop links to cameras no longer connected while keeping board identity.
            handler = dai.CalibrationHandler.fromJson(prepared)
            connected = set(self._profile.calibratable_sockets) & set(
                handler.getEepromData().cameraData
            )
            prepared = reconcile(handler, connected).eepromToJson()
        return prepared

    def _write(self, calibration: dict):
        try:
            self._device.flashCalibration(dai.CalibrationHandler.fromJson(calibration))
        except (dai.EepromError, RuntimeError) as error:
            raise CalibrationWriteFailed(
                f"Flashing calibration failed: {error}"
            ) from error


def _sorted_cameras(calibration: dict):
    return sorted(calibration["cameraData"], key=lambda entry: entry[0])


def _matches(left, right):
    """Compare calibration JSON, allowing float rounding from the EEPROM round trip."""
    if isinstance(left, (int, float)) and isinstance(right, (int, float)):
        return math.isclose(left, right, rel_tol=1e-5, abs_tol=1e-6)
    if isinstance(left, dict) and isinstance(right, dict):
        return left.keys() == right.keys() and all(
            _matches(left[key], right[key]) for key in left
        )
    if isinstance(left, list) and isinstance(right, list):
        return len(left) == len(right) and all(
            _matches(a, b) for a, b in zip(left, right)
        )
    return left == right
