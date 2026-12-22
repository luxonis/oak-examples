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
        self._matcher = cv2.StereoSGBM_create(
            minDisparity=self._min_disparity, numDisparities=disparities, blockSize=5,
            P1=8 * 25, P2=32 * 25, disp12MaxDiff=1, uniquenessRatio=12,
            speckleWindowSize=80, speckleRange=2,
        )
        self._scale = float(left.K[0, 0]) * self._baseline
        self._sizes = sizes

    def preview(self, frames: tuple, roi: tuple) -> dict:
        with self._lock:
            gray = [img if img.ndim == 2 else cv2.cvtColor(img, cv2.COLOR_BGR2GRAY) for img in frames]
            sizes = tuple(img.shape[:2][::-1] for img in gray)
            if sizes != self._sizes:
                self._configure(sizes)
            rectified = [cv2.remap(img, *maps, cv2.INTER_LINEAR) for img, maps in zip(gray, self._maps)]
            disparity = self._matcher.compute(*rectified).astype(np.float32) / 16.0
            distance_px = self._sign * disparity
            luma = rectified[0].astype(np.float32)
            local_variance = cv2.blur(luma * luma, (7, 7)) - cv2.blur(luma, (7, 7)) ** 2
            valid = (disparity >= self._min_disparity) & (distance_px > 0.5) & (local_variance > 9)
            depth = np.divide(self._scale, distance_px, out=np.zeros_like(disparity), where=valid)
            h, w = depth.shape
            x0, y0, x1, y1 = roi
            region = depth[int(y0 * h):max(int(y1 * h), int(y0 * h) + 1),
                           int(x0 * w):max(int(x1 * w), int(x0 * w) + 1)]
            samples = region[region > 0]
            fraction = len(samples) / region.size

            intensity = (255 * (1 - np.clip((depth - 30) / 470, 0, 1))).astype(np.uint8)
            colors = cv2.applyColorMap(intensity, cv2.COLORMAP_TURBO)
            image = cv2.cvtColor(rectified[0], cv2.COLOR_GRAY2BGR)
            blended = cv2.addWeighted(image, 0.35, colors, 0.65, 0)
            image[valid] = blended[valid]
            ok, jpeg = cv2.imencode(".jpg", image, [cv2.IMWRITE_JPEG_QUALITY, 78])
            if not ok:
                raise CalibrationError("Could not render the depth preview.")
            return {
                "jpeg": base64.b64encode(jpeg).decode(),
                "medianCm": float(np.median(samples)) if len(samples) >= 16 and fraction >= 0.1 else None,
                "validFraction": fraction,
            }
