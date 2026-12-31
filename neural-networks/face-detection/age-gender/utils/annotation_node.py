from typing import cast
from typing import List
import depthai as dai
from depthai_nodes import GatheredData

from depthai_nodes import SECONDARY_COLOR
from depthai.beta import Predictions, Classifications
from depthai_nodes.utils import AnnotationHelper


class AnnotationNode(dai.node.HostNode):
    def __init__(self) -> None:
        super().__init__()

    def build(
        self,
        gather_data_msg: dai.Node.Output,
    ) -> "AnnotationNode":
        self.link_args(gather_data_msg)
        return self

    def process(self, gather_data_msg: dai.Buffer) -> None:
        gather_data_msg = cast(
            GatheredData[dai.ImgDetections, dai.MessageGroup], gather_data_msg
        )
        img_detections_msg: dai.ImgDetections = gather_data_msg.reference_data
        assert isinstance(img_detections_msg, dai.ImgDetections)

        age_gender_msg_group_list: List[dai.MessageGroup] = gather_data_msg.items
        assert isinstance(age_gender_msg_group_list, list)
        assert all(
            isinstance(msg, dai.MessageGroup) for msg in age_gender_msg_group_list
        )

        assert len(img_detections_msg.detections) == len(age_gender_msg_group_list)

        annotations = AnnotationHelper()

        for img_detection_msg, age_gender_msg_group in zip(
            img_detections_msg.detections, age_gender_msg_group_list
        ):
            age_msg: Predictions = age_gender_msg_group["0"]
            assert isinstance(age_msg, Predictions)
            gender_msg: Classifications = age_gender_msg_group["1"]
            assert isinstance(gender_msg, Classifications)

            xmin, ymin, xmax, ymax = img_detection_msg.getBoundingBox().getOuterRect()

            annotations.draw_rectangle(
                (xmin, ymin),
                (xmax, ymax),
            )

            annotations.draw_text(
                text=f"{gender_msg.getTopClass()[0]}; {int(age_msg.getFirstPrediction() * 100)}",
                position=(xmin + 0.005, ymin + 0.025),
                size=20,
                color=SECONDARY_COLOR,
            )

        annotations_msg = annotations.build(
            timestamp=img_detections_msg.getTimestamp(),
            sequence_num=img_detections_msg.getSequenceNum(),
        )

        self.out.send(annotations_msg)
