import logging
import threading
from time import monotonic
from typing import List

import cv2
import depthai as dai
import numpy as np

from utils.server import MJPEGServer

logger = logging.getLogger(__name__)

HTTP_SERVER_PORT = 8083
FRAME_INTERVAL = 1 / 10  # Keep the HTTP stream at 10 FPS regardless of model FPS.


FONT = cv2.FONT_HERSHEY_SIMPLEX
COLOR = (0, 255, 0)


class MJPEGStreamer(dai.node.HostNode):
    def __init__(self) -> None:
        super().__init__()
        self._next_frame_time = 0.0

    def build(
        self, preview: dai.Node.Output, nn: dai.Node.Output, labels: List[str]
    ) -> "MJPEGStreamer":
        self.link_args(preview, nn)
        self.sendProcessingToPipeline(True)

        # Start server
        self.server = MJPEGServer(("0.0.0.0", HTTP_SERVER_PORT))
        self.labels = labels
        th = threading.Thread(target=self.server.serve_forever)
        th.daemon = True
        th.start()
        logger.info("To view the MJPEG stream go to http://localhost:8083")

        return self

    def _draw_detection(self, img: np.ndarray, detection: dai.ImgDetection):
        height, width, _ = img.shape

        # Denormalize bounding box
        x1 = int(detection.xmin * width)
        x2 = int(detection.xmax * width)
        y1 = int(detection.ymin * height)
        y2 = int(detection.ymax * height)

        try:
            label = self.labels[detection.label]
        except Exception as _:
            label = detection.label

        new_img = cv2.putText(img, str(label), (x1 + 10, y1 + 15), FONT, 0.5, COLOR, 1)
        new_img = cv2.putText(
            new_img,
            str(round(detection.confidence * 100, 2)),
            (x1 + 10, y1 + 35),
            FONT,
            0.5,
            COLOR,
            1,
        )
        new_img = cv2.rectangle(new_img, (x1, y1), (x2, y2), COLOR, FONT)
        return new_img

    def process(self, preview: dai.Buffer, nn: dai.ImgDetections) -> None:
        assert isinstance(preview, dai.ImgFrame)

        now = monotonic()
        if now < self._next_frame_time or not self.server.requested.is_set():
            return
        # Keep a steady cadence across camera jitter, without a burst after idle time.
        if now - self._next_frame_time >= FRAME_INTERVAL:
            self._next_frame_time = now
        self._next_frame_time += FRAME_INTERVAL

        frame = preview.getCvFrame().copy()

        for detection in nn.detections:
            frame = self._draw_detection(frame, detection)

        ok, jpeg = cv2.imencode(".jpg", frame)
        if ok:
            self.server.publish(jpeg.tobytes())
