"""Encode frames while preserving their aspect ratio."""

import base64
import cv2

MAX_EDGE = 448


def jpeg_data_url(frame, max_edge=MAX_EDGE):
    """Encode a BGR frame, optionally limiting its longest edge.

    Args:
        frame: Source or crop in BGR format.
        max_edge: Maximum output edge; defaults to the d3-lite image input limit.
    """
    height, width = frame.shape[:2]
    ratio = min(1, max_edge / max(height, width))
    if ratio < 1:
        frame = cv2.resize(
            frame,
            (max(1, round(width * ratio)), max(1, round(height * ratio))),
            interpolation=cv2.INTER_AREA,
        )
    ok, encoded = cv2.imencode(".jpg", frame, [cv2.IMWRITE_JPEG_QUALITY, 85])
    if not ok:
        raise ValueError("Could not encode the camera frame.")
    return "data:image/jpeg;base64," + base64.b64encode(encoded).decode("ascii")
