from typing import Dict, Tuple
import depthai as dai

from depthai_nodes.utils import AnnotationHelper


class TrackableObject:
    def __init__(self, side: int):
        self.side = side
        self.counted = False


class AnnotationNode(dai.node.HostNode):
    def __init__(self) -> None:
        super().__init__()
        self._axis = "x"
        self._axis_position = 0.5
        self._trackable_objects: Dict[int, TrackableObject] = {}
        self._crossing_margin = 0.02
        self._counter = [0, 0, 0, 0]

    def build(
        self,
        tracklets: dai.Node.Output,
        axis: str = None,
        axis_position: float = None,
    ) -> "AnnotationNode":
        self.link_args(tracklets)
        if axis is not None:
            self.set_axis(axis)
        if axis_position is not None:
            self.set_axis_position(axis_position)
        return self

    def set_axis(self, axis: str) -> None:
        if axis not in ["x", "y"]:
            raise ValueError("Axis must be either 'x' or 'y'.")
        self._axis = axis

    def set_axis_position(self, axis_position: float) -> None:
        if axis_position < 0 or axis_position > 1:
            raise ValueError("Axis position must be between 0 and 1.")
        self._axis_position = axis_position

    def process(self, tracklets: dai.Buffer) -> None:
        assert isinstance(tracklets, dai.Tracklets)

        self._annotations = AnnotationHelper()

        for t in tracklets.tracklets:
            if t.status == dai.Tracklet.TrackingStatus.REMOVED:
                self._trackable_objects.pop(t.id, None)
                continue
            if t.status == dai.Tracklet.TrackingStatus.LOST:
                continue

            centroid = self._calculate_centroid(t.roi)
            side = self._side(centroid)
            track = self._trackable_objects.get(t.id)
            if t.status == dai.Tracklet.TrackingStatus.NEW or track is None:
                self._trackable_objects[t.id] = TrackableObject(side)
            elif not track.counted and side != 0:
                if track.side != 0 and side != track.side:
                    offset = 0 if self._axis == "y" else 2
                    self._counter[offset + int(side > 0)] += 1
                    track.counted = True
                track.side = side

            self._draw_tracklet(t.id, centroid)

        self._draw_axis()
        self._draw_count_and_status()

        annotations_msg = self._annotations.build(
            timestamp=tracklets.getTimestamp(),
            sequence_num=tracklets.getSequenceNum(),
        )

        self.out.send(annotations_msg)

    def _calculate_centroid(self, roi: dai.Rect) -> Tuple[float, float]:
        x1 = roi.topLeft().x
        y1 = roi.topLeft().y
        x2 = roi.bottomRight().x
        y2 = roi.bottomRight().y
        return ((x2 - x1) / 2 + x1, (y2 - y1) / 2 + y1)

    def _side(self, centroid: Tuple[float, float]) -> int:
        # Ignore jitter inside the band until the center clears either edge.
        position = centroid[0] if self._axis == "y" else centroid[1]
        if position < self._axis_position - self._crossing_margin:
            return -1
        if position > self._axis_position + self._crossing_margin:
            return 1
        return 0

    def _draw_tracklet(self, id: int, centroid: Tuple[float, float]) -> None:
        self._annotations.draw_text(
            text="ID {}".format(id),
            position=centroid,
            size=8,
        )
        self._annotations.draw_circle(center=centroid, radius=0.02, thickness=4)

    def _draw_axis(self) -> None:
        pt1, pt2 = (
            ((self._axis_position, 0.0), (self._axis_position, 1.0))
            if self._axis == "y"
            else ((0.0, self._axis_position), (1.0, self._axis_position))
        )
        self._annotations.draw_line(pt1, pt2)

    def _draw_count_and_status(self) -> None:
        text = (
            f"Left: {self._counter[0]}; Right: {self._counter[1]}"
            if self._axis == "y"
            else f"Up: {self._counter[2]}; Down: {self._counter[3]}"
        )
        self._annotations.draw_text(
            text=text,
            position=(0.1, 0.1),
            size=16,
        )
