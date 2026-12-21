import cv2
import depthai as dai
import numpy as np
from typing import Tuple
from depthai_nodes.utils import AnnotationHelper


class Filter:
    def __init__(self, _lambda, _sigma) -> None:
        self._lambda = _lambda
        self._sigma = _sigma
        self.wlsFilter = cv2.ximgproc.createDisparityWLSFilterGeneric(False)

    def increase_lambda(self) -> None:
        if self._lambda < 255 * 100:
            self._lambda += 100

    def decrease_lambda(self) -> None:
        if self._lambda > 0:
            self._lambda -= 100

    def increase_sigma(self) -> None:
        if self._sigma < 10:
            self._sigma += 0.1
            self._sigma = round(self._sigma, 2)

    def decrease_sigma(self) -> None:
        if self._sigma > 0:
            self._sigma -= 0.1
            self._sigma = round(self._sigma, 2)

    def filter(
        self, disparity, right, depthScaleFactor
    ) -> Tuple[np.ndarray, np.ndarray]:
        # https://github.com/opencv/opencv_contrib/blob/master/modules/ximgproc/include/opencv2/ximgproc/disparity_filter.hpp#L92
        self.wlsFilter.setLambda(self._lambda)
        # https://github.com/opencv/opencv_contrib/blob/master/modules/ximgproc/include/opencv2/ximgproc/disparity_filter.hpp#L99
        self.wlsFilter.setSigmaColor(self._sigma)
        filteredDisp = self.wlsFilter.filter(disparity, right)

        # Z in millimeters; nonpositive disparity is invalid.
        with np.errstate(divide="ignore"):  # Should be safe to ignore div by zero here
            # raw depth values
            depth = depthScaleFactor / filteredDisp
        depth = np.nan_to_num(depth, nan=0.0, posinf=0.0, neginf=0.0)
        depth[filteredDisp <= 0] = 0
        depthFrame = np.clip(depth, 0, np.iinfo(np.uint16).max).astype(np.uint16)

        return filteredDisp, depthFrame


class WLSFilter(dai.node.HostNode):
    def __init__(self) -> None:
        super().__init__()
        self._filter_window = Filter(_lambda=8000, _sigma=1.5)

        image_type = [dai.Node.DatatypeHierarchy(dai.DatatypeEnum.ImgFrame, True)]
        self.depth_frame = self.createOutput(possibleDatatypes=image_type)
        self.filtered_disp = self.createOutput(possibleDatatypes=image_type)
        self.input_color = self.createOutput(possibleDatatypes=image_type)
        self.wls_color = self.createOutput(possibleDatatypes=image_type)
        self.native_color = self.createOutput(possibleDatatypes=image_type)
        self.annotations = self.createOutput(
            possibleDatatypes=[
                dai.Node.DatatypeHierarchy(dai.DatatypeEnum.ImgAnnotations, True)
            ]
        )

    def build(
        self,
        disparity: dai.Node.Output,
        rectified_right: dai.Node.Output,
        native_disparity: dai.Node.Output,
        max_disparity: float,
        baseline_mm: float,
        disparity_scale: float,
    ) -> "WLSFilter":
        self.link_args(disparity, rectified_right, native_disparity)
        self._disp_multiplier = 255 / max_disparity
        self._baseline = baseline_mm
        self._disparity_scale = disparity_scale
        return self

    def process(
        self, disparity: dai.ImgFrame, right: dai.ImgFrame, native: dai.ImgFrame
    ) -> None:
        if disparity.getSequenceNum() != native.getSequenceNum():
            return
        disparity_frame = disparity.getFrame()
        right_frame = right.getFrame()
        focal = disparity.getTransformation().getIntrinsicMatrix()[0][0]
        # Use the disparity grid and its effective encoded units. RVC2 device
        # post-processing may add an integer normalization after subpixel.
        depthScaleFactor = self._baseline * focal * self._disparity_scale
        filteredDisp, depthFrame = self._filter_window.filter(
            disparity_frame, right_frame, depthScaleFactor
        )
        # One fixed scale keeps the colors comparable across all three views.
        for output, values in (
            (self.input_color, disparity_frame),
            (self.native_color, native.getFrame()),
            (self.wls_color, filteredDisp),
        ):
            scaled = cv2.convertScaleAbs(values, alpha=self._disp_multiplier)
            colored = cv2.applyColorMap(scaled, cv2.COLORMAP_JET)
            colored[values <= 0] = 0
            output.send(
                self.create_img_frame(colored, dai.ImgFrame.Type.BGR888i, disparity)
            )

        scaled_wls = np.clip(filteredDisp * self._disp_multiplier, 0, 255).astype(
            np.uint8
        )
        self.filtered_disp.send(
            self.create_img_frame(scaled_wls, dai.ImgFrame.Type.RAW8, disparity)
        )

        max_value = depthFrame.max()
        if max_value == 0:
            color_arr = np.zeros(
                (depthFrame.shape[0], depthFrame.shape[1], 3),
                dtype=np.uint8,
            )
        else:
            color_arr = cv2.cvtColor(
                ((depthFrame / max_value) * 255).astype(np.uint8),
                cv2.COLOR_GRAY2BGR,
            )

        # Outputs are on the disparity grid. Take all metadata from disparity:
        # rectified right can differ in grid (RVC2) and timestamps (RVC4).
        depth_fr = dai.ImgFrame()
        depth_fr.setCvFrame(color_arr, dai.ImgFrame.Type.BGR888i)
        depth_fr.setBufferMetadataFrom(disparity)
        depth_fr.setTransformation(disparity.getTransformation())
        self.depth_frame.send(depth_fr)

        annots = AnnotationHelper()

        annots.draw_text(
            "Press 'l'/'L' to decrease/increase lambda (min 0, max 25500)",
            position=(0.02, 0.05),
            color=(0, 0, 0, 1),
            background_color=(1, 1, 1, 0.7),
            size=8,
        )

        annots.draw_text(
            f"Lambda: {self._filter_window._lambda}",
            position=(0.02, 0.12),
            color=(0, 0, 0, 1),
            background_color=(1, 1, 1, 0.7),
            size=8,
        )

        annots.draw_text(
            "Press 's'/'S' to decrease/increase sigma (min 0, max 10)",
            position=(0.02, 0.19),
            color=(0, 0, 0, 1),
            background_color=(1, 1, 1, 0.7),
            size=8,
        )

        annots.draw_text(
            f"Sigma: {self._filter_window._sigma}",
            position=(0.02, 0.26),
            color=(0, 0, 0, 1),
            background_color=(1, 1, 1, 0.7),
            size=8,
        )

        annots_msg = annots.build(disparity.getTimestamp(), disparity.getSequenceNum())
        annots_msg.setBufferMetadataFrom(disparity)
        annots_msg.setTransformation(disparity.getTransformation())
        self.annotations.send(annots_msg)

    def handle_key(self, key: int) -> None:
        if key == ord("l"):
            self._filter_window.decrease_lambda()
        elif key == ord("L"):
            self._filter_window.increase_lambda()
        elif key == ord("s"):
            self._filter_window.decrease_sigma()
        elif key == ord("S"):
            self._filter_window.increase_sigma()

    def create_img_frame(
        self, frame, type: dai.ImgFrame.Type, source: dai.ImgFrame
    ) -> dai.ImgFrame:
        img_frame = dai.ImgFrame()
        img_frame.setWidth(frame.shape[1])
        img_frame.setHeight(frame.shape[0])
        img_frame.setType(type)
        img_frame.setFrame(frame)
        img_frame.setBufferMetadataFrom(source)
        img_frame.setTransformation(source.getTransformation())

        return img_frame
