"""DepthAI CalibrationHandler <-> Rig mapping, CBA intrinsics loading, and EEPROM readback."""

from pathlib import Path
from typing import Dict, Optional, Sequence, Tuple

import depthai as dai
import numpy as np

from .camera_calibration import CameraCalib, Rig

_SPEC = ("x", "y", "z")


def _socket(name: str) -> dai.CameraBoardSocket:
    return getattr(dai.CameraBoardSocket, name)


def _valid_intrinsics(K: np.ndarray, dist: np.ndarray, w: int, h: int) -> bool:
    return (
        K.shape == (3, 3)
        and bool(np.isfinite(K).all())
        and K[0, 0] > 0
        and K[1, 1] > 0
        and w > 0
        and h > 0
        and len(dist) > 0
        and bool(np.isfinite(dist).all())
    )


def read_stored_intrinsics(
    device: dai.Device,
    features: Sequence[dai.CameraFeatures],
    intrinsics_file: Optional[Path] = None,
) -> Tuple[Dict[str, CameraCalib], Dict[str, dict]]:
    """Load reusable intrinsics per socket (from intrinsics_file, else CBA EEPROM, else Device EEPROM).

    Returns (socket -> CameraCalib, socket -> summary dict for the UI).
    """
    calibs: Dict[str, CameraCalib] = {}
    summary: Dict[str, dict] = {}
    file_handler = dai.CalibrationHandler(str(intrinsics_file)) if intrinsics_file else None
    dev_handler = device.readCalibration2()

    for f in features:
        s = f.socket.name
        found: Optional[Tuple[CameraCalib, str, Optional[int]]] = None

        # Priority 1: explicit --intrinsics-file
        if file_handler is not None:
            try:
                K, w, h = file_handler.getDefaultIntrinsics(f.socket)
                dist = np.asarray(file_handler.getDistortionCoefficients(f.socket), dtype=np.float64)
                model = file_handler.getDistortionModel(f.socket)
                lens = file_handler.getLensPosition(f.socket)
                K = np.asarray(K, dtype=np.float64)
                if _valid_intrinsics(K, dist, w, h):
                    fisheye = model == dai.CameraModel.Fisheye
                    found = (
                        CameraCalib(
                            K,
                            dist[:4] if fisheye else dist,
                            "fisheye" if fisheye else "perspective",
                            (int(w), int(h)),
                            source="reused",
                        ),
                        intrinsics_file.name,
                        int(lens) if 0 <= int(lens) <= 255 else None,
                    )
            except RuntimeError:
                pass

        # Priority 2: per-camera CBA EEPROM (FFC modules)
        if found is None and hasattr(device, "readCBACalibration2"):
            try:
                cba = device.readCBACalibration2(f.socket)
                K, w, h = cba.getDefaultIntrinsics()
                dist = np.asarray(cba.getDistortionCoefficients(), dtype=np.float64)
                model = cba.getDistortionModel()
                lens = cba.getLensPosition()
                K = np.asarray(K, dtype=np.float64)
                if _valid_intrinsics(K, dist, w, h):
                    fisheye = model == dai.CameraModel.Fisheye
                    found = (
                        CameraCalib(
                            K,
                            dist[:4] if fisheye else dist,
                            "fisheye" if fisheye else "perspective",
                            (int(w), int(h)),
                            source="reused",
                        ),
                        "CBA EEPROM",
                        int(lens) if 0 <= int(lens) <= 255 else None,
                    )
            except (RuntimeError, AttributeError):
                pass

        # Priority 3: device EEPROM
        if found is None:
            try:
                K, w, h = dev_handler.getDefaultIntrinsics(f.socket)
                dist = np.asarray(dev_handler.getDistortionCoefficients(f.socket), dtype=np.float64)
                model = dev_handler.getDistortionModel(f.socket)
                lens = dev_handler.getLensPosition(f.socket)
                K = np.asarray(K, dtype=np.float64)
                if _valid_intrinsics(K, dist, w, h):
                    fisheye = model == dai.CameraModel.Fisheye
                    found = (
                        CameraCalib(
                            K,
                            dist[:4] if fisheye else dist,
                            "fisheye" if fisheye else "perspective",
                            (int(w), int(h)),
                            source="reused",
                        ),
                        "Device EEPROM",
                        int(lens) if 0 <= int(lens) <= 255 else None,
                    )
            except RuntimeError:
                pass

        if found is not None:
            calib, source, lens = found
            calibs[s] = calib
            summary[s] = {
                "available": True,
                "source": source,
                "width": calib.size[0],
                "height": calib.size[1],
                "model": calib.model,
                "lensPosition": lens,
            }
        else:
            summary[s] = {
                "available": False,
                "source": None,
                "width": 0,
                "height": 0,
                "model": None,
                "lensPosition": None,
            }
    return calibs, summary


def rig_from_handler(
    handler: dai.CalibrationHandler,
    board_cfg: dict,
    sizes: Dict[str, Tuple[int, int]],
) -> Rig:
    """Build a Rig from stored EEPROM calibration. Missing cameras/links are skipped."""
    rig = Rig({}, {})
    for name, (w, h) in sizes.items():
        if w <= 0 or h <= 0:
            continue
        try:
            K = np.asarray(handler.getCameraIntrinsics(_socket(name), w, h), dtype=np.float64)
            dist = np.asarray(handler.getDistortionCoefficients(_socket(name)), dtype=np.float64)
            fisheye = handler.getDistortionModel(_socket(name)) == dai.CameraModel.Fisheye
        except RuntimeError:
            continue
        if not _valid_intrinsics(K, dist, w, h):
            continue
        rig.cameras[name] = CameraCalib(
            K,
            dist[:4] if fisheye else dist,
            "fisheye" if fisheye else "perspective",
            (w, h),
            source="stored",
        )
    for name, cam in board_cfg.get("cameras", {}).items():
        to = cam.get("extrinsics", {}).get("to_cam")
        if name in rig.cameras and to in rig.cameras:
            try:
                rig.extrinsics[(name, to)] = np.asarray(
                    handler.getCameraExtrinsics(_socket(name), _socket(to)), dtype=np.float64
                )
            except RuntimeError:
                pass
    stereo = board_cfg.get("stereo_config")
    if stereo and stereo.get("left_cam") in rig.cameras and stereo.get("right_cam") in rig.cameras:
        try:
            rig.rectification = (
                np.asarray(handler.getStereoLeftRectificationRotation(), dtype=np.float64),
                np.asarray(handler.getStereoRightRectificationRotation(), dtype=np.float64),
            )
        except RuntimeError:
            pass
    return rig


def clear_extrinsic_links(
    handler: dai.CalibrationHandler, sockets: Sequence[str]
) -> dai.CalibrationHandler:
    """Clear previous camera extrinsic links on active sockets before writing new ones."""
    data = handler.getEepromData()
    active = {_socket(s) for s in sockets}
    for s in active:
        if s in data.cameraData:
            data.cameraData[s].extrinsics = dai.Extrinsics()
    return dai.CalibrationHandler(data)


def apply_rig(
    handler: dai.CalibrationHandler,
    rig: Rig,
    board_cfg: dict,
    board_info: Tuple[str, str] = ("", ""),
) -> dai.CalibrationHandler:
    """Write a calibrated Rig into a CalibrationHandler (preserving IMU & unrelated fields)."""
    handler = clear_extrinsic_links(handler, list(rig.cameras.keys()))
    cams = board_cfg["cameras"]
    eeprom = handler.getEepromData()
    if not eeprom.boardName and board_info[0]:
        handler.setBoardInfo(board_info[0], board_info[1])

    for name, calib in rig.cameras.items():
        s = _socket(name)
        handler.setCameraIntrinsics(s, calib.K.tolist(), int(calib.size[0]), int(calib.size[1]))
        dist = np.asarray(calib.dist, dtype=np.float64).reshape(-1)
        if len(dist) < 14:
            dist = np.pad(dist, (0, 14 - len(dist)))
        handler.setDistortionCoefficients(s, dist[:14].tolist())
        handler.setFov(s, float(cams[name]["hfov"]))
        handler.setCameraType(
            s, dai.CameraModel.Fisheye if calib.model == "fisheye" else dai.CameraModel.Perspective
        )
        if cams[name].get("hasAutofocus"):
            handler.setLensPosition(s, int(cams[name].get("lensPosition", 135)))

    for (src, dst), T in rig.extrinsics.items():
        spec = cams[src].get("extrinsics", {}).get("specTranslation", {})
        handler.setCameraExtrinsics(
            _socket(src),
            _socket(dst),
            T[:3, :3].tolist(),
            T[:3, 3].tolist(),
            [float(spec.get(a, 0.0)) for a in _SPEC],
        )

    if rig.rectification is not None and board_cfg.get("stereo_config"):
        stereo = board_cfg["stereo_config"]
        handler.setStereoLeft(_socket(stereo["left_cam"]), rig.rectification[0].tolist())
        handler.setStereoRight(_socket(stereo["right_cam"]), rig.rectification[1].tolist())

    data = handler.getEepromData()
    data.stereoUseSpecTranslation = False
    data.stereoEnableDistortionCorrection = True
    data.version = 7
    return dai.CalibrationHandler(data)


def verify_flashed_calibration(
    device: dai.Device,
    previous: dai.CalibrationHandler,
    updated: dai.CalibrationHandler,
    board_cfg: dict,
) -> None:
    """Verify the stereo settings, preserved IMU calibration, and autofocus positions."""
    flashed = device.readCalibration2()
    actual = flashed.eepromToJson()
    expected = updated.eepromToJson()
    before = previous.eepromToJson()
    for field in ("stereoUseSpecTranslation", "stereoEnableDistortionCorrection"):
        if actual[field] != expected[field]:
            raise RuntimeError(f"EEPROM readback mismatch for {field}.")
    for field in ("imuExtrinsics", "imuCalibrationParams"):
        if actual[field] != before[field]:
            raise RuntimeError(f"EEPROM readback changed {field}.")
    for name, cam in board_cfg.get("cameras", {}).items():
        if not cam.get("enabled") or not cam.get("hasAutofocus"):
            continue
        s = _socket(name)
        expected_lens = int(updated.getLensPosition(s))
        actual_lens = int(flashed.getLensPosition(s))
        if actual_lens != expected_lens:
            raise RuntimeError(
                f"Flashed lens position mismatch on {cam['name']} ({name}): "
                f"expected {expected_lens}, got {actual_lens}."
            )
