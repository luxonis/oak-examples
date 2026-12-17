import logging

import math

import depthai as dai

logger = logging.getLogger(__name__)

LENS_STEP = 3

TEXT_COLOR = (1.0, 1.0, 1.0, 1.0)
BACKGROUND_COLOR = (0.0, 0.0, 0.0, 1.0)


class DepthDrivenFocus(dai.node.HostNode):
    def __init__(self) -> None:
        super().__init__()
        self._lens_pos = 150
        self._lens_min = 0
        self._lens_max = 255
        self.output = self.createOutput(
            possibleDatatypes=[
                dai.Node.DatatypeHierarchy(dai.DatatypeEnum.ImgAnnotations, True)
            ]
        )

    def build(
        self, control_queue: dai.InputQueue, face_detection: dai.Node.Output
    ) -> "DepthDrivenFocus":
        self.link_args(face_detection)
        self.control_queue = control_queue
        self.sendProcessingToPipeline(False)
        return self

    def process(self, face_detection: dai.SpatialImgDetections) -> None:
        closest_dist = None
        for detection in face_detection.detections:
            if valid_depth(detection.spatialCoordinates):
                dist = int(calculate_distance(detection.spatialCoordinates))
                if closest_dist is None or dist < closest_dist:
                    closest_dist = dist

        if closest_dist is not None:
            new_lens_pos = max(
                self._lens_min, min(get_lens_position(closest_dist), self._lens_max)
            )
            if new_lens_pos != self._lens_pos and new_lens_pos != 255:
                self._lens_pos = new_lens_pos

                logger.info("Setting automatic focus, lens position:  %s", new_lens_pos)
                ctrl = dai.CameraControl()
                ctrl.setManualFocus(self._lens_pos)
                self.control_queue.send(ctrl)

        img_annotations = dai.ImgAnnotations()
        annotation = dai.ImgAnnotation()
        text_dist_annot = dai.TextAnnotation()
        if closest_dist is not None:
            text_dist_annot.text = f"Face distance: {closest_dist / 1000:.2f} m"
        else:
            text_dist_annot.text = "Face distance: Not detected"
        text_dist_annot.fontSize = 15
        text_dist_annot.textColor = dai.Color(*TEXT_COLOR)
        text_dist_annot.backgroundColor = dai.Color(*BACKGROUND_COLOR)
        text_dist_annot.position = dai.Point2f(0.05, 0.05, True)
        annotation.texts.append(text_dist_annot)

        text_lens_annot = dai.TextAnnotation()
        text_lens_annot.text = f"Lens position: {self._lens_pos:.2f}"
        text_lens_annot.fontSize = 15
        text_lens_annot.textColor = dai.Color(*TEXT_COLOR)
        text_lens_annot.backgroundColor = dai.Color(*BACKGROUND_COLOR)
        text_lens_annot.position = dai.Point2f(0.05, 0.1, True)
        annotation.texts.append(text_lens_annot)
        img_annotations.annotations.append(annotation)
        img_annotations.setTimestamp(face_detection.getTimestamp())
        img_annotations.setSequenceNum(face_detection.getSequenceNum())
        transformation = face_detection.getTransformation()
        if transformation is not None:
            img_annotations.setTransformation(transformation)

        self.output.send(img_annotations)


def get_lens_position(dist):
    # = 150 - A10*0.0242 + 0.00000412*A10^2
    return int(150 - dist * 0.0242 + 0.00000412 * dist**2)


def valid_depth(coords: dai.Point3f):
    return math.isfinite(coords.z) and coords.z > 0.0


def calculate_distance(coords: dai.Point3f):
    return math.sqrt(coords.x**2 + coords.y**2 + coords.z**2)
