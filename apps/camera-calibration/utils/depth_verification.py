"""Measure live stereo depth with the calibration computed by this session."""

import base64
import threading

import cv2
import numpy as np

from .camera_calibration import CalibrationError, Rig, scale_intrinsics, transform


class DepthVerification:
    def __init__(self, rig: Rig, left: str, right: str) -> None:
        pose = transform(rig, left, right)
        if pose is None or rig.rectification is None:
            raise CalibrationError("This calibration has no rectified stereo pair.")
        self._cameras = rig.cameras[left], rig.cameras[right]
        self._rotations = rig.rectification
        t = self._rotations[1] @ pose[:3, 3]
        if abs(t[0]) < 0.01 or abs(t[1]) > abs(t[0]):
            raise CalibrationError("Live depth verification needs a horizontal stereo pair.")
        self._baseline = abs(float(t[0]))
        self._sign = 1 if t[0] < 0 else -1
        self._lock = threading.Lock()
        self._sizes = None

    def _configure(self, sizes: tuple) -> None:
        left, right = (scale_intrinsics(cam, size) for cam, size in zip(self._cameras, sizes))
        out_size = left.size
        self._maps = []
        for cam, rotation in zip((left, right), self._rotations):
            init = (
                cv2.fisheye.initUndistortRectifyMap
                if cam.model == "fisheye"
                else cv2.initUndistortRectifyMap
            )
            self._maps.append(init(cam.K, cam.dist, rotation, left.K, out_size, cv2.CV_16SC2))
        disparities = min(128, (out_size[0] // 4) // 16 * 16)
        if disparities < 16:
            raise CalibrationError("Stereo preview is too small to measure depth.")
        self._min_disparity = 0 if self._sign > 0 else -disparities
        self._reverse_min = -(self._min_disparity + disparities - 1)
        block = 7
        settings = dict(
            numDisparities=disparities,
            blockSize=block,
            P1=8 * block**2,
            P2=32 * block**2,
            disp12MaxDiff=1,
            uniquenessRatio=12,
            speckleWindowSize=100,
            speckleRange=2,
            mode=cv2.STEREO_SGBM_MODE_SGBM_3WAY,
        )
        self._matcher = cv2.StereoSGBM_create(minDisparity=self._min_disparity, **settings)
        self._reverse_matcher = cv2.StereoSGBM_create(minDisparity=self._reverse_min, **settings)
        self._scale = float(left.K[0, 0]) * self._baseline
        self._sizes = sizes

    def preview(self, frames: tuple, roi: tuple, view: str = "camera") -> dict:
        with self._lock:
            gray = [img if img.ndim == 2 else cv2.cvtColor(img, cv2.COLOR_BGR2GRAY) for img in frames]
            sizes = tuple(img.shape[:2][::-1] for img in gray)
            if sizes != self._sizes:
                self._configure(sizes)
            rectified = [cv2.remap(img, *maps, cv2.INTER_LINEAR) for img, maps in zip(gray, self._maps)]
            disparity = self._matcher.compute(*rectified).astype(np.float32) / 16.0
            reverse = self._reverse_matcher.compute(*rectified[::-1]).astype(np.float32) / 16.0
            h, w = disparity.shape
            right_x = np.rint(np.arange(w) - disparity).astype(np.int32)
            matched = np.take_along_axis(reverse, np.clip(right_x, 0, w - 1), axis=1)
            consistent = (
                (right_x >= 0) & (right_x < w) & (matched >= self._reverse_min)
                & (np.abs(disparity + matched) <= 1.0)
            )
            distance_px = self._sign * disparity
            luma = rectified[0].astype(np.float32)
            local_variance = cv2.blur(luma * luma, (7, 7)) - cv2.blur(luma, (7, 7)) ** 2
            valid = consistent & (disparity >= self._min_disparity) & (distance_px > 0.5) & (local_variance > 9)
            depth = np.divide(self._scale, distance_px, out=np.zeros_like(disparity), where=valid)
            x0, y0, x1, y1 = roi
            region = depth[int(y0 * h):max(int(y1 * h), int(y0 * h) + 1),
                           int(x0 * w):max(int(x1 * w), int(x0 * w) + 1)]
            samples = region[region > 0]
            fraction = len(samples) / region.size

            image = rectified[0]
            if view == "depth":
                intensity = (255 * (1 - np.clip((depth - 30) / 470, 0, 1))).astype(np.uint8)
                image = cv2.applyColorMap(intensity, cv2.COLORMAP_VIRIDIS)
                image[~valid] = 0
            ok, jpeg = cv2.imencode(".jpg", image, [cv2.IMWRITE_JPEG_QUALITY, 90])
            if not ok:
                raise CalibrationError("Could not render the depth preview.")
            return {
                "jpeg": base64.b64encode(jpeg).decode(),
                "size": [w, h],
                "medianCm": float(np.median(samples)) if len(samples) >= 16 and fraction >= 0.1 else None,
                "validFraction": fraction,
            }
