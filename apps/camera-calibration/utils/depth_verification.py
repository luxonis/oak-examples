"""Measure live stereo depth with the calibration computed by this session."""

import base64
import threading
import time
from datetime import timedelta
from typing import Optional, Tuple

import cv2
import depthai as dai
import numpy as np

from .camera_calibration import CalibrationError, Rig, scale_intrinsics, transform

# The RVC4 stereo pyramid requires aligned input dimensions.
STEREO_SIZE = (640, 480)
SUBPIXEL_BITS = 4
SUBPIXEL_SCALE = 1 << SUBPIXEL_BITS


class NativeStereo:
    """Run the standard device StereoDepth matcher on already rectified pairs."""

    def __init__(self, pipeline: dai.Pipeline) -> None:
        stereo = pipeline.create(dai.node.StereoDepth)
        stereo.setInputResolution(STEREO_SIZE)
        stereo.setRectification(False)
        stereo.setDepthAlign(dai.StereoDepthConfig.AlgorithmControl.DepthAlign.RECTIFIED_LEFT)
        stereo.setSubpixelFractionalBits(SUBPIXEL_BITS)
        self._inputs = [
            port.createInputQueue(maxSize=1, blocking=False)
            for port in (stereo.left, stereo.right)
        ]
        self._disparity = stereo.disparity.createOutputQueue(maxSize=1, blocking=False)
        self._lock = threading.Lock()
        self._sequence = 0

    def match(self, left: np.ndarray, right: np.ndarray) -> np.ndarray:
        with self._lock:
            self._sequence += 1
            timestamp = dai.Clock.now()
            w, h = STEREO_SIZE
            for queue, image, socket in zip(
                self._inputs, (left, right), (dai.CameraBoardSocket.CAM_B, dai.CameraBoardSocket.CAM_C)
            ):
                frame = dai.ImgFrame()
                frame.setData(image.tobytes())
                frame.setType(dai.ImgFrame.Type.RAW8)
                frame.setWidth(w)
                frame.setStride(w)
                frame.setHeight(h)
                frame.setInstanceNum(socket)
                frame.setSequenceNum(self._sequence)
                frame.setTimestamp(timestamp)
                frame.setTimestampDevice(timestamp)
                if not queue.trySend(frame):
                    raise CalibrationError("Stereo input is busy. Waiting for the next pair.")

            deadline = time.monotonic() + 0.6
            while (remaining := deadline - time.monotonic()) > 0:
                output = self._disparity.get(timedelta(seconds=remaining))
                if output is None:
                    break
                if output.getSequenceNum() == self._sequence:
                    return output.getFrame().astype(np.float32) / SUBPIXEL_SCALE
            raise CalibrationError("Waiting for disparity from the device.")


class DepthVerification:
    def __init__(self, rig: Rig, left: str, right: str, stereo: NativeStereo) -> None:
        pose = transform(rig, left, right)
        if pose is None or rig.rectification is None:
            raise CalibrationError("This calibration has no rectified stereo pair.")
        self._stereo = stereo
        self._cameras = rig.cameras[left], rig.cameras[right]
        self._rotations = rig.rectification
        t = self._rotations[1] @ pose[:3, 3]
        if abs(t[0]) < 0.01 or abs(t[1]) > abs(t[0]):
            raise CalibrationError("Live depth verification needs a horizontal stereo pair.")
        self._baseline = abs(float(t[0]))
        self._reverse = t[0] > 0
        self._lock = threading.Lock()
        self._sizes = None
        self._captured_at: Optional[float] = None

    def _configure(self, sizes: tuple) -> None:
        left, right = (scale_intrinsics(cam, size) for cam, size in zip(self._cameras, sizes))
        w, h = STEREO_SIZE
        scale = min(w / left.size[0], h / left.size[1])
        visible_w, visible_h = (round(value * scale) for value in left.size)
        pad_x, pad_y = (w - visible_w) // 2, (h - visible_h) // 2
        self._crop = np.s_[pad_y:pad_y + visible_h, pad_x:pad_x + visible_w]
        projection = left.K.copy()
        projection[:2] *= scale
        projection[0, 2] += pad_x
        projection[1, 2] += pad_y

        self._maps = []
        for cam, rotation in zip((left, right), self._rotations):
            init = (
                cv2.fisheye.initUndistortRectifyMap
                if cam.model == "fisheye"
                else cv2.initUndistortRectifyMap
            )
            self._maps.append(init(cam.K, cam.dist, rotation, projection, STEREO_SIZE, cv2.CV_16SC2))
        self._scale = float(projection[0, 0]) * self._baseline
        self._sizes = sizes

    def _measure_frame(self, frames: tuple) -> Tuple[np.ndarray, np.ndarray]:
        gray = [img if img.ndim == 2 else cv2.cvtColor(img, cv2.COLOR_BGR2GRAY) for img in frames]
        sizes = tuple(img.shape[:2][::-1] for img in gray)
        if sizes != self._sizes:
            self._configure(sizes)
        rect_left, rect_right = (
            cv2.remap(img, *maps, cv2.INTER_LINEAR) for img, maps in zip(gray, self._maps)
        )
        if self._reverse:
            disparity = cv2.flip(self._stereo.match(cv2.flip(rect_left, 1), cv2.flip(rect_right, 1)), 1)
        else:
            disparity = self._stereo.match(rect_left, rect_right)
        disparity = disparity[self._crop]
        depth = np.divide(self._scale, disparity, out=np.zeros_like(disparity), where=disparity > 0)
        return rect_left[self._crop], depth

    def preview(
        self, frames: tuple, roi: tuple, view: str = "overlay", *,
        captured_at: Optional[float] = None, last_frame: Optional[str] = None,
    ) -> dict:
        with self._lock:
            if captured_at is None or captured_at != self._captured_at:
                self._image, self._depth = self._measure_frame(frames)
                self._captured_at = captured_at

            depth = self._depth
            h, w = depth.shape
            x0, y0, x1, y1 = roi
            x, y = int(x0 * w), int(y0 * h)
            region = depth[y:max(int(y1 * h), y + 1), x:max(int(x1 * w), x + 1)]
            samples = region[region > 0]
            fraction = len(samples) / region.size
            response = {
                "size": [w, h],
                "medianCm": float(np.median(samples)) if len(samples) >= 16 and fraction >= 0.1 else None,
                "validFraction": fraction,
            }
            if captured_at is not None:
                token = f"{captured_at}:{view}"
                response["frame"] = token
                if token == last_frame:
                    return response

            image = self._image
            if view != "camera":
                valid = depth > 0
                intensity = (255 * (1 - np.clip((depth - 30) / 470, 0, 1))).astype(np.uint8)
                colors = cv2.applyColorMap(intensity, cv2.COLORMAP_VIRIDIS)
                if view == "overlay":
                    image = cv2.cvtColor(image, cv2.COLOR_GRAY2BGR)
                    image[valid] = cv2.addWeighted(image, 0.55, colors, 0.45, 0)[valid]
                else:
                    image = colors
                    image[~valid] = 0
            ok, jpeg = cv2.imencode(".jpg", image, [cv2.IMWRITE_JPEG_QUALITY, 90])
            if not ok:
                raise CalibrationError("Could not render the depth preview.")
            response["jpeg"] = base64.b64encode(jpeg).decode()
            return response
