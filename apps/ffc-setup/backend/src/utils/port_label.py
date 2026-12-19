"""Draw the port and sensor name in the corner of a camera stream."""

import depthai as dai
from depthai_nodes.utils import AnnotationHelper

TEXT_POSITION = (0.02, 0.06)
TEXT_SIZE = 28
TEXT_COLOR = (1.0, 1.0, 1.0, 1.0)
BACKGROUND_COLOR = (0.0, 0.0, 0.0, 0.6)


class PortLabel(dai.node.HostNode):
    def __init__(self) -> None:
        super().__init__()
        self.labels = self.createOutput(
            possibleDatatypes=[
                dai.Node.DatatypeHierarchy(dai.DatatypeEnum.ImgAnnotations, True)
            ]
        )
        self._text = ""

    def build(self, frames: dai.Node.Output, text: str):
        """Label every message of `frames` with `text`, matched by timestamp."""
        self._text = text
        self.link_args(frames)
        return self

    def process(self, frame: dai.Buffer):
        helper = AnnotationHelper()
        helper.draw_text(
            self._text,
            TEXT_POSITION,
            color=TEXT_COLOR,
            background_color=BACKGROUND_COLOR,
            size=TEXT_SIZE,
        )
        self.labels.send(
            helper.build(
                timestamp=frame.getTimestamp(), sequence_num=frame.getSequenceNum()
            )
        )
