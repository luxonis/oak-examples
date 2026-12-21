import depthai as dai

from depthai_nodes.node.base_host_node import BaseHostNode


class MergeImgDetections(BaseHostNode):
    """Merge aligned tiles until the next frame arrives, even as the grid changes."""

    def __init__(self) -> None:
        super().__init__()
        self._pending: dai.ImgDetections | None = None
        self._detections: list[dai.ImgDetection] = []

    def build(self, input: dai.Node.Output) -> "MergeImgDetections":
        self.link_args(input)
        return self

    def process(self, msg: dai.Buffer) -> None:
        if not isinstance(msg, dai.ImgDetections):
            raise TypeError(f"Expected ImgDetections, got {type(msg)}")

        if self._pending is not None:
            if msg.getTimestamp() < self._pending.getTimestamp():
                return
            if msg.getTimestamp() > self._pending.getTimestamp():
                self._pending.detections = self._detections
                self.out.send(self._pending)
                self._pending = None
                self._detections = []

        if self._pending is None:
            self._pending = dai.ImgDetections()
            self._pending.setBufferMetadataFrom(msg)
            self._pending.setTransformation(msg.getTransformation())
        self._detections.extend(msg.detections)
