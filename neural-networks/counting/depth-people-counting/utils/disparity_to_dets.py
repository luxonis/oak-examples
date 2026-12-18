import depthai as dai
import numpy as np
import cv2
from typing import Sequence


class DisparityToDetections(dai.node.HostNode):
    """
    Extracts object bounding boxes from disparity maps.

    Args:
        disparity (dai.Node.Output): Input disparity map.
        max_disparity (float): Maximum disparity value used for normalization or filtering.
        reference_size (tuple): Width and height used to define ROI, area and opening kernel.
        disparity_threshold (int): Minimum disparity, exclusive, on a 0–255 scale.
        roi (Tuple[int, int, int, int]): Region of interest defined as (xmin, ymin, xmax, ymax).
            Bounding boxes will only be extracted within this area. By default, the whole frame is used.
        area_threshold (int): Minimum area of bounding boxes to be extracted.
            This is arbitrary and can be changed to suit the application. By default, bounding boxes with area larger than 5000 pixels are extracted.

    Returns:
        dai.ImgDetections: Detected bounding boxes.
    """

    def __init__(self):
        super().__init__()

    def build(
        self,
        disparity: dai.Node.Output,
        max_disparity: float,
        reference_size: tuple[int, int],
        disparity_threshold: int,
        roi: tuple = None,
        area_threshold: int = 5000,
    ) -> "DisparityToDetections":
        self.max_disparity = max_disparity
        self.reference_size = reference_size
        self.disparity_threshold = disparity_threshold
        self.roi = roi
        self.area_threshold = area_threshold
        self.link_args(disparity)
        return self

    def process(self, disparity_msg: dai.Buffer):
        assert isinstance(disparity_msg, dai.ImgFrame)
        disparity_frame = disparity_msg.getCvFrame()
        disparity_frame = disparity_frame * (255 / self.max_disparity)
        disparity_frame = disparity_frame.astype(np.uint8)

        # Stereo post-processing can decimate disparity relative to the input.
        height, width = disparity_frame.shape
        sx, sy = width / self.reference_size[0], height / self.reference_size[1]
        contours = self.get_contours(disparity_frame, sx, sy)
        dets_msg = self.get_detections(contours, disparity_frame, sx * sy)
        dets_msg.setTimestamp(disparity_msg.getTimestamp())
        dets_msg.setSequenceNum(disparity_msg.getSequenceNum())
        dets_msg.setTimestampDevice(disparity_msg.getTimestampDevice())
        dets_msg.setTransformation(disparity_msg.getTransformation())
        self.out.send(dets_msg)

    def get_detections(
        self, contours, disparity_frame, area_scale
    ) -> dai.ImgDetections:
        dets = dai.ImgDetections()
        if len(contours) != 0:
            c = max(contours, key=cv2.contourArea)
            xmin, ymin, w, h = cv2.boundingRect(c)
            area = w * h

            if area > self.area_threshold * area_scale:
                det = dai.ImgDetection()
                det.label = 0
                det.confidence = 1.0
                frame_height, frame_width = disparity_frame.shape
                det.xmin = xmin / frame_width
                det.ymin = ymin / frame_height
                det.xmax = (xmin + w) / frame_width
                det.ymax = (ymin + h) / frame_height
                dets.detections = [det]

        return dets

    def get_contours(self, disparity_frame, sx, sy) -> Sequence[np.ndarray]:
        offset = (0, 0)
        if self.roi is not None:
            xmin, ymin, xmax, ymax = self.roi
            offset = (round(xmin * sx), round(ymin * sy))
            disparity_frame = disparity_frame[
                offset[1] : round(ymax * sy), offset[0] : round(xmax * sx)
            ]
        _, thresh = cv2.threshold(
            disparity_frame, self.disparity_threshold, 255, cv2.THRESH_BINARY
        )
        kernel_size = (2 * round(18 * sx) + 1, 2 * round(18 * sy) + 1)
        blob = cv2.morphologyEx(
            thresh,
            cv2.MORPH_OPEN,
            cv2.getStructuringElement(cv2.MORPH_ELLIPSE, kernel_size),
        )
        edged = cv2.Canny(blob, 20, 80)
        contours, _ = cv2.findContours(
            edged, cv2.RETR_LIST, cv2.CHAIN_APPROX_SIMPLE, offset=offset
        )

        return contours
