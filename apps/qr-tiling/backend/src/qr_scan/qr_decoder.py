import depthai as dai
import numpy as np
from pyzbar.pyzbar import decode as pyzbar_decode

from depthai_nodes.node import BaseHostNode


class QRDecoder(BaseHostNode):
    """Decodes QR codes from detected bounding boxes."""

    def __init__(self) -> None:
        super().__init__()
        self._decode_enabled = True
        self._last_decoded: str = ""

    def build(
        self,
        input_frame: dai.Node.Output,
        input_detections: dai.Node.Output,
        decode_enabled: bool = True,
    ) -> "QRDecoder":
        self.link_args(input_frame, input_detections)
        self._decode_enabled = decode_enabled
        return self

    def process(self, input_frame: dai.ImgFrame, input_detections: dai.Buffer) -> None:
        frame = input_frame.getCvFrame()
        assert isinstance(input_detections, dai.ImgDetections)

        for det in input_detections.detections:
            det.labelName = " "
            if self._decode_enabled:
                bbox = self._denormalize_bbox(frame, det)
                decoded_text = self._decode_qr(frame, bbox)
                det.labelName = decoded_text if decoded_text else " "
        input_detections.setSequenceNum(input_frame.getSequenceNum())
        self.out.send(input_detections)

    def _decode_qr(self, frame: np.ndarray, bbox: np.ndarray) -> str:
        """Decode QR code in the given bounding box."""
        if bbox[1] >= bbox[3] or bbox[0] >= bbox[2]:
            return ""

        # A tile can cut through a code. Retry on a larger crop of the original
        # frame, but only accept codes whose center is inside this detection.
        for margin in (5, 50):
            x1, y1, x2, y2 = self._expand_bbox(bbox, frame, margin)
            for code in pyzbar_decode(frame[y1:y2, x1:x2]):
                cx = x1 + code.rect.left + code.rect.width / 2
                cy = y1 + code.rect.top + code.rect.height / 2
                if bbox[0] <= cx < bbox[2] and bbox[1] <= cy < bbox[3]:
                    text = code.data.decode("utf-8")
                    if text != self._last_decoded:
                        self._last_decoded = text
                    return text
        return ""

    def set_decode(self, value: bool) -> None:
        self._decode_enabled = value

    @property
    def decode_enabled(self) -> bool:
        return self._decode_enabled

    @staticmethod
    def _denormalize_bbox(frame: np.ndarray, det) -> np.ndarray:
        """Return clipped pixel bounds from the rotated detection rectangle."""
        height, width = frame.shape[:2]
        bbox = det.getBoundingBox().denormalize(width, height).getOuterRect()
        return np.clip(bbox, 0, (width, height, width, height)).astype(int)

    @staticmethod
    def _expand_bbox(
        bbox: np.ndarray, frame: np.ndarray, percentage: float
    ) -> np.ndarray:
        """Expand the bounding box by a percentage."""
        bbox = bbox.copy()
        h_expand = (bbox[3] - bbox[1]) * (percentage / 100)
        w_expand = (bbox[2] - bbox[0]) * (percentage / 100)
        bbox[0] = max(0, bbox[0] - w_expand)
        bbox[1] = max(0, bbox[1] - h_expand)
        bbox[2] = min(frame.shape[1], bbox[2] + w_expand)
        bbox[3] = min(frame.shape[0], bbox[3] + h_expand)
        return bbox.astype(int)
