"""Draw Dynamic Calibration's per-cell image coverage as green cells over each camera stream.

Each overlay also carries the camera's name, as `CameraLabel` does for cameras
outside the calibration group.
"""

import threading
from typing import Optional

import depthai as dai
from depthai_nodes.utils import AnnotationHelper

from .camera_label import draw_label

MAXIMUM_ALPHA = 0.4


class CoverageOverlay(dai.node.HostNode):
    def __init__(self) -> None:
        super().__init__()
        self.outputs: dict[dai.CameraBoardSocket, dai.Node.Output] = {}
        self._coverage: dict[dai.CameraBoardSocket, list[list[float]]] = {}
        self._labels: dict[dai.CameraBoardSocket, str] = {}
        self._lock = threading.Lock()

    def build(
        self,
        previews: dict[dai.CameraBoardSocket, dai.Node.Output],
        labels: dict[dai.CameraBoardSocket, str],
    ):
        self._labels = labels
        self.outputs = {
            socket: self.createOutput(
                possibleDatatypes=[
                    dai.Node.DatatypeHierarchy(dai.DatatypeEnum.ImgAnnotations, True)
                ]
            )
            for socket in previews
        }
        sync = self.createSubnode(dai.node.Sync)
        for socket, output in previews.items():
            output.link(sync.inputs[socket.name])
        self.link_args(sync.out)
        return self

    def update(self, coverage: Optional[dai.CoverageData]):
        """Show `coverage`, or clear the overlay with None."""
        with self._lock:
            self._coverage = (
                dict(coverage.coveragePerCell) if coverage is not None else {}
            )

    def process(self, frames: dai.MessageGroup):
        with self._lock:
            coverage = self._coverage
        for socket, output in self.outputs.items():
            output.send(
                _annotate(
                    coverage.get(socket), self._labels[socket], frames[socket.name]
                )
            )


def _annotate(cells: Optional[list[list[float]]], label: str, frame: dai.Buffer):
    helper = AnnotationHelper()
    if cells:
        rows, columns = len(cells), len(cells[0])
        for row in range(rows):
            for column in range(columns):
                value = cells[row][column]
                if value <= 0:
                    continue
                alpha = MAXIMUM_ALPHA * min(value, 1.0)
                helper.draw_rectangle(
                    top_left=(column / columns, row / rows),
                    bottom_right=((column + 1) / columns, (row + 1) / rows),
                    outline_color=(0, 1, 0, alpha),
                    fill_color=(0, 1, 0, alpha),
                )
    draw_label(helper, label)
    return helper.build(
        timestamp=frame.getTimestamp(), sequence_num=frame.getSequenceNum()
    )
