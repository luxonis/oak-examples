"""Build the pipeline for one calibration group.

Every color and mono camera streams an H.264 preview with its name drawn on it.
Cameras in the active group feed full-resolution frames to DynamicCalibration;
their previews are scaled down from those frames and carry a coverage overlay.
When the group holds a stereo pair, a colorized disparity preview, computed from
the preview frames, shows the effect of the calibration on depth.
"""

from datetime import timedelta
from typing import Optional

import cv2
import depthai as dai
from depthai_nodes.node import ApplyDepthColormap

from .camera_label import CameraLabel, camera_label
from .coverage_overlay import CoverageOverlay
from .device_profile import DeviceProfile

SYNC_ATTEMPTS = 5
OVERLAY_SUFFIX = " overlay"
DEPTH_TOPIC = "Depth"


class CalibrationPipeline:
    def __init__(
        self,
        pipeline: dai.Pipeline,
        profile: DeviceProfile,
        calibration: dai.CalibrationHandler,
        group: list[dai.CameraBoardSocket],
        stereo_pair: Optional[tuple[dai.CameraBoardSocket, dai.CameraBoardSocket]],
    ) -> None:
        self._pipeline = pipeline
        # DepthAI adds an implicit AutoCalibration node to any pipeline without
        # a DynamicCalibration node, such as while FFC poses are missing. It
        # would recalibrate on its own, and fails on a rig that is not linked.
        pipeline.setAutoCalibrationMode(dai.Pipeline.AutoCalibrationMode.OFF)
        self._profile = profile
        self._fps = profile.fps
        self.topics: dict[str, tuple[dai.Node.Output, str]] = {}
        self.dynamic_calibration: Optional[dai.node.DynamicCalibration] = None
        self.coverage: Optional[CoverageOverlay] = None
        calibration_outputs = {}
        previews = {}
        encoded_previews = {}
        for socket in profile.calibratable_sockets:
            camera = self._create_camera(socket, calibration)
            info = profile.camera(socket)
            if socket in group:
                # One output per camera, with the preview scaled down from it. On an
                # OAK 4 FFC with five cameras, an OV9282 given a second output
                # streamed nothing at all (DepthAI 3.12.2, Luxonis OS 1.51.1).
                calibration_outputs[socket] = self._request(
                    camera, info.calibration_size
                )
                previews[socket] = self._scale(
                    calibration_outputs[socket], info.preview_size
                )
            else:
                previews[socket] = self._request(camera, info.preview_size)
            encoded_previews[socket] = self._encode(previews[socket])
            self.topics[socket.name] = (encoded_previews[socket], socket.name)
        if stereo_pair is not None:
            self._add_depth_preview(previews[stereo_pair[0]], previews[stereo_pair[1]])
        if len(group) >= 2:
            self._add_dynamic_calibration(
                calibration_outputs,
                {socket: encoded_previews[socket] for socket in group},
            )
        for socket in profile.calibratable_sockets:
            if f"{socket.name}{OVERLAY_SUFFIX}" not in self.topics:
                self._add_label(socket, encoded_previews[socket])

    def _create_camera(
        self, socket: dai.CameraBoardSocket, calibration: dai.CalibrationHandler
    ):
        camera = self._pipeline.create(dai.node.Camera).build(socket)
        info = self._profile.camera(socket)
        if info.has_autofocus and socket in calibration.getEepromData().cameraData:
            # Intrinsics are valid only at the lens position they were calibrated at.
            camera.initialControl.setManualFocus(calibration.getLensPosition(socket))
        return camera

    def _request(self, camera: dai.node.Camera, size: tuple[int, int]):
        return camera.requestOutput(
            size, dai.ImgFrame.Type.NV12, fps=self._fps, enableUndistortion=False
        )

    def _scale(self, output: dai.Node.Output, size: tuple[int, int]):
        manip = self._pipeline.create(dai.node.ImageManip)
        manip.initialConfig.setOutputSize(*size)
        # NV12 needs 1.5 bytes per pixel; the device pads rows beyond that.
        manip.setMaxOutputFrameSize(size[0] * size[1] * 2)
        output.link(manip.inputImage)
        return manip.out

    def _encode(self, output: dai.Node.Output):
        encoder = self._pipeline.create(dai.node.VideoEncoder)
        encoder.setDefaultProfilePreset(
            self._fps, dai.VideoEncoderProperties.Profile.H264_MAIN
        )
        output.link(encoder.input)
        return encoder.out

    def _add_dynamic_calibration(
        self,
        inputs: dict[dai.CameraBoardSocket, dai.Node.Output],
        previews: dict[dai.CameraBoardSocket, dai.Node.Output],
    ):
        node = self._pipeline.create(dai.node.DynamicCalibration)
        node.sync.setSyncThreshold(timedelta(seconds=1.0 / self._fps))
        node.sync.setSyncAttempts(SYNC_ATTEMPTS)
        for socket, output in inputs.items():
            output.link(node.inputs[socket.name])
        coverage = self._pipeline.create(CoverageOverlay).build(
            previews, {socket: self._label(socket) for socket in previews}
        )
        for socket, output in coverage.outputs.items():
            self.topics[f"{socket.name}{OVERLAY_SUFFIX}"] = (output, socket.name)
        self.dynamic_calibration = node
        self.coverage = coverage

    def _add_label(self, socket: dai.CameraBoardSocket, preview: dai.Node.Output):
        label = self._pipeline.create(CameraLabel).build(preview, self._label(socket))
        self.topics[f"{socket.name}{OVERLAY_SUFFIX}"] = (label.labels, socket.name)

    def _label(self, socket: dai.CameraBoardSocket):
        return camera_label(socket, self._profile.camera(socket).sensor_name)

    def _add_depth_preview(self, left: dai.Node.Output, right: dai.Node.Output):
        stereo = self._pipeline.create(dai.node.StereoDepth).build(
            left, right, dai.node.StereoDepth.PresetMode.DEFAULT
        )
        colored = self._pipeline.create(ApplyDepthColormap).build(stereo.disparity)
        colored.setColormap(cv2.COLORMAP_JET)
        self.topics[DEPTH_TOPIC] = (colored.out, DEPTH_TOPIC)
