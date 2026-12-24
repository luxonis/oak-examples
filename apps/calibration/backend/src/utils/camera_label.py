"""Draw a camera's socket and sensor name in the corner of its stream."""

import depthai as dai
from depthai_nodes.utils import AnnotationHelper

TEXT_POSITION = (0.02, 0.06)
TEXT_SIZE = 28
TEXT_COLOR = (1.0, 1.0, 1.0, 1.0)
BACKGROUND_COLOR = (0.0, 0.0, 0.0, 0.6)


def camera_label(socket: dai.CameraBoardSocket, sensor_name: str):
    return f"{socket.name} ({sensor_name})"


def draw_label(helper: AnnotationHelper, text: str):
    helper.draw_text(
        text,
        TEXT_POSITION,
        color=TEXT_COLOR,
        background_color=BACKGROUND_COLOR,
        size=TEXT_SIZE,
    )


class CameraLabel(dai.node.HostNode):
    """Label every frame of a camera outside the calibration group with its name."""

    def __init__(self) -> None:
        super().__init__()
        self.labels = self.createOutput(
            possibleDatatypes=[
                dai.Node.DatatypeHierarchy(dai.DatatypeEnum.ImgAnnotations, True)
            ]
        )
        self._text = ""

    def build(self, frames: dai.Node.Output, text: str):
        self._text = text
        self.link_args(frames)
        return self

    def process(self, frame: dai.Buffer):
        helper = AnnotationHelper()
        draw_label(helper, self._text)
        self.labels.send(
            helper.build(
                timestamp=frame.getTimestamp(), sequence_num=frame.getSequenceNum()
            )
        )
