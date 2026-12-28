"""Stream an H.264 preview of every color and mono camera, labeled with its port."""

import depthai as dai

from .camera_ports import Camera
from .port_label import PortLabel

LABEL_SUFFIX = " label"
# The automatic bitrate is about 1 Mbit/s at the preview size, which turns blocky
# when a camera moves.
PREVIEW_BITRATE_KBPS = 4000


def label_topic(camera: Camera):
    return f"{camera.socket.name}{LABEL_SUFFIX}"


class SetupPipeline:
    def __init__(self, pipeline: dai.Pipeline, cameras: list[Camera]) -> None:
        self._pipeline = pipeline
        # DepthAI otherwise adds an AutoCalibration node that recalibrates the
        # stereo cameras at every start. A setup app must not change calibration.
        pipeline.setAutoCalibrationMode(dai.Pipeline.AutoCalibrationMode.OFF)
        self.topics: dict[str, dai.Node.Output] = {}
        for camera in cameras:
            if camera.streamable:
                self._add_preview(camera)

    def _add_preview(self, camera: Camera):
        node = self._pipeline.create(dai.node.Camera).build(camera.socket)
        preview = node.requestOutput(
            camera.preview_size, dai.ImgFrame.Type.NV12, fps=camera.preview_fps
        )
        encoder = self._pipeline.create(dai.node.VideoEncoder)
        encoder.setDefaultProfilePreset(
            camera.preview_fps, dai.VideoEncoderProperties.Profile.H264_MAIN
        )
        encoder.setBitrateKbps(PREVIEW_BITRATE_KBPS)
        preview.link(encoder.input)
        label = self._pipeline.create(PortLabel).build(encoder.out, camera.label)
        self.topics[camera.socket.name] = encoder.out
        self.topics[label_topic(camera)] = label.labels
