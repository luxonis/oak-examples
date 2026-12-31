import base64
from dataclasses import dataclass, field
from datetime import datetime, timezone
from functools import cached_property

import cv2
import depthai as dai
import numpy as np

from depthai_pipeline.geometry import DEPTH_SIZE, CameraProjection, reference_key

_EXPECTED_CLOUD_POINTS = DEPTH_SIZE[0] * DEPTH_SIZE[1]
_EXPECTED_CLOUD_BYTES = _EXPECTED_CLOUD_POINTS * 12
_VOID12 = np.dtype((np.void, 12))
_FLOAT32_EXP_MASK = np.uint32(0x7F800000)
_FLOAT32_ABS_MASK = np.uint32(0x7FFFFFFF)


def _raw_cloud_points(cloud):
    if hasattr(cloud, "getData") and not (
        hasattr(cloud, "isColor") and cloud.isColor()
    ):
        data = cloud.getData()
        if (
            isinstance(data, np.ndarray)
            and data.nbytes == _EXPECTED_CLOUD_BYTES
            and data.flags.c_contiguous
            and data.ctypes.data % 4 == 0
        ):
            return data.view(np.float32).reshape(-1, 3)
    raw = cloud.getPoints()
    if (
        isinstance(raw, np.ndarray)
        and raw.dtype == np.float32
        and raw.flags.c_contiguous
    ):
        return raw
    return np.ascontiguousarray(raw, dtype=np.float32)


def point_validity_masks(raw_points, depth_values=None):
    """Compute exact (valid_finite, valid_nonzero) masks using uint16/uint32 bitmasks."""
    if not (
        isinstance(raw_points, np.ndarray)
        and raw_points.dtype == np.float32
        and raw_points.flags.c_contiguous
    ):
        raw_points = np.ascontiguousarray(raw_points, dtype=np.float32)
    u = raw_points.view(np.uint32)
    finite = (
        ((u[:, 0] & _FLOAT32_EXP_MASK) != _FLOAT32_EXP_MASK)
        & ((u[:, 1] & _FLOAT32_EXP_MASK) != _FLOAT32_EXP_MASK)
        & ((u[:, 2] & _FLOAT32_EXP_MASK) != _FLOAT32_EXP_MASK)
    )
    if depth_values is not None:
        if depth_values.dtype == np.uint16:
            with np.errstate(over="ignore", under="ignore"):
                depth_valid = (depth_values - np.uint16(1)) < np.uint16(65534)
        else:
            depth_valid = (depth_values > 0) & (depth_values < 65535)
        valid_finite = depth_valid & finite
    else:
        valid_finite = finite
    nonzero = ((u[:, 0] | u[:, 1] | u[:, 2]) & _FLOAT32_ABS_MASK) != np.uint32(0)
    return valid_finite, valid_finite & nonzero


def gather_points(points, mask):
    """Gather selected (N, 3) float32 rows via a 12-byte void view."""
    if not (
        isinstance(points, np.ndarray)
        and points.dtype == np.float32
        and points.flags.c_contiguous
    ):
        points = np.ascontiguousarray(points, dtype=np.float32)
    return points.view(_VOID12).ravel()[mask].view(np.float32).reshape(-1, 3)


def point_cloud_from_array(points, reference):
    """Populate a dai.PointCloudData via raw byte copy instead of setPoints()."""
    cloud = stamp(dai.PointCloudData(), reference)
    contiguous = (
        points
        if (
            isinstance(points, np.ndarray)
            and points.dtype == np.float32
            and points.flags.c_contiguous
        )
        else np.ascontiguousarray(points, dtype=np.float32)
    )
    if contiguous.ndim != 2 or contiguous.shape[1] != 3:
        raise ValueError(
            f"Expected (N, 3) float32 points, received {contiguous.shape}."
        )
    cloud.setData(contiguous.view(np.uint8).reshape(-1))
    cloud.setWidth(len(contiguous))
    cloud.setHeight(1)
    return cloud


@dataclass
class SceneFrame:
    cloud: dai.PointCloudData
    color: dai.ImgFrame
    left: dai.ImgFrame
    right: dai.ImgFrame
    depth: dai.ImgFrame
    projection: CameraProjection
    generation: int
    captured_at: str = ""
    _raw_points_cache: np.ndarray | None = field(default=None, repr=False)

    @cached_property
    def _raw_points(self):
        if self._raw_points_cache is not None:
            return self._raw_points_cache
        return _raw_cloud_points(self.cloud)

    @cached_property
    def _validity_masks(self):
        return point_validity_masks(self._raw_points, self.depth.getFrame().reshape(-1))

    @cached_property
    def valid_mask(self):
        return self._validity_masks[1]

    @cached_property
    def valid_points(self):
        return gather_points(self._raw_points, self.valid_mask)

    @cached_property
    def points(self):
        pts = np.array(self._raw_points, dtype=np.float32, copy=True)
        invalid = ~self._validity_masks[0]
        if invalid.any():
            pts[invalid] = 0
        return pts

    @cached_property
    def image(self):
        data = self.color.getData()
        width, height = self.color.getWidth(), self.color.getHeight()
        stride = self.color.getStride()
        luminance = np.ndarray(
            (height, width), np.uint8, buffer=data, strides=(stride, 1)
        )
        chroma = np.ndarray(
            (height // 2, width // 2, 2),
            np.uint8,
            buffer=data,
            offset=self.color.getPlaneStride(),
            strides=(stride, 2, 1),
        )
        return cv2.cvtColorTwoPlane(luminance, chroma, cv2.COLOR_YUV2BGR_NV12)

    @cached_property
    def filtered_cloud(self):
        filtered = point_cloud_from_array(self.points, self.cloud)
        filtered.setTransformation(self.cloud.getTransformation())
        return filtered

    @property
    def sequence(self):
        return self.cloud.getSequenceNum()


def stamp(message, reference):
    message.setBufferMetadataFrom(reference)
    return message


def jpeg(image):
    success, encoded = cv2.imencode(".jpg", image, [cv2.IMWRITE_JPEG_QUALITY, 85])
    if not success:
        raise RuntimeError("Could not encode the camera image.")
    return base64.b64encode(encoded).decode("ascii")


def mono_frame(frame):
    if frame.getType() != dai.ImgFrame.Type.NV12:
        return frame
    pixels = np.ndarray(
        (frame.getHeight(), frame.getWidth()),
        np.uint8,
        buffer=frame.getData(),
        offset=frame.fb.p1Offset,
        strides=(frame.getStride(), 1),
    )
    result = dai.ImgFrame()
    result.setCvFrame(pixels.copy(), dai.ImgFrame.Type.GRAY8)
    result.setBufferMetadataFrom(frame)
    result.setTransformation(frame.getTransformation())
    return result


def read_scene(group, generation):
    cloud, color, left, right = (
        group[name] for name in ("pointCloud", "color", "left", "right")
    )
    if any(
        reference_key(message) != reference_key(cloud)
        for message in (color, left, right)
    ):
        raise RuntimeError(
            "The cloud and images do not share a calibrated reference frame."
        )
    depth = group["depth"]
    if (
        cloud.getSequenceNum() != depth.getSequenceNum()
        or cloud.getTimestamp() != depth.getTimestamp()
        or cloud.getTimestampDevice() != depth.getTimestampDevice()
    ):
        raise RuntimeError("Aligned depth and point cloud must identify one frame.")
    if (depth.getWidth(), depth.getHeight()) != DEPTH_SIZE:
        raise RuntimeError(
            f"RGB-aligned depth returned {(depth.getWidth(), depth.getHeight())}, expected {DEPTH_SIZE}."
        )
    if (
        reference_key(depth) != reference_key(cloud)
        or depth.getTransformation().getSize() != DEPTH_SIZE
    ):
        raise RuntimeError(
            "Aligned depth calibration must match the cloud reference and depth grid."
        )
    raw_points = None
    data = (
        cloud.getData()
        if hasattr(cloud, "getData")
        and not (hasattr(cloud, "isColor") and cloud.isColor())
        else None
    )
    if not (isinstance(data, np.ndarray) and data.nbytes == _EXPECTED_CLOUD_BYTES):
        raw_points = _raw_cloud_points(cloud)
        if raw_points.shape != (_EXPECTED_CLOUD_POINTS, 3):
            raise RuntimeError(
                f"Expected an organized {DEPTH_SIZE} point cloud, received {raw_points.shape}."
            )
    return SceneFrame(
        cloud=cloud,
        color=color,
        left=mono_frame(left),
        right=mono_frame(right),
        depth=depth,
        projection=CameraProjection.from_frame(color),
        generation=generation,
        captured_at=datetime.now(timezone.utc).isoformat(),
        _raw_points_cache=raw_points,
    )


def object_boxes(batch, projection):
    objects = []
    for item in batch.items:
        points = np.asarray(item.xyz_mm)
        bbox = projection.bounds(points)
        if bbox is not None:
            objects.append(
                {
                    "candidate_id": item.candidate_id,
                    "bbox": bbox,
                    "center_mm": points.mean(axis=0).astype(float).tolist(),
                }
            )
    return objects


def candidate_preview(frame, plane):
    valid = np.isfinite(frame.points).all(axis=1) & (
        np.linalg.norm(frame.points, axis=1) > 0
    )
    distance = np.abs(frame.points @ np.asarray(plane.normal) + plane.offset_mm)
    pixels, _ = frame.projection.project(frame.points[valid & (distance < 10)])
    pixels = np.rint(pixels).astype(np.int32)
    width, height = frame.projection.size
    pixels = pixels[
        (pixels[:, 0] >= 0)
        & (pixels[:, 0] < width)
        & (pixels[:, 1] >= 0)
        & (pixels[:, 1] < height)
    ]
    mask = np.zeros((height, width), dtype=np.uint8)
    if len(pixels):
        mask[pixels[:, 1], pixels[:, 0]] = 255
        mask = cv2.dilate(mask, np.ones((5, 5), np.uint8))
    image = frame.image.copy()
    chosen = mask != 0
    image[chosen] = (image[chosen] * 0.35 + np.array((100, 235, 70)) * 0.65).astype(
        np.uint8
    )
    return jpeg(image)


def annotated_image(image, objects):
    result = image.copy()
    scale = max(0.45, image.shape[1] / 1400)
    for detected_object in objects:
        x1, y1, x2, y2 = map(round, detected_object["bbox"])
        dimensions = dimension_label(detected_object)
        cv2.rectangle(
            result, (x1, y1), (x2, y2), (130, 230, 60), max(2, round(scale * 2))
        )
        cv2.putText(
            result,
            f"ID {detected_object['track_id']} | {dimensions}",
            (max(0, x1), max(round(25 * scale), y1 - 8)),
            cv2.FONT_HERSHEY_SIMPLEX,
            scale,
            (130, 230, 60),
            max(1, round(scale)),
            cv2.LINE_AA,
        )
    return result


def metadata_record(message):
    transformation = message.getTransformation()
    extrinsics = transformation.getExtrinsics()
    return {
        "size": list(transformation.getSize()),
        "intrinsics": transformation.getIntrinsicMatrix(),
        "distortion_model": str(transformation.getDistortionModel()),
        "distortion_coefficients": transformation.getDistortionCoefficients(),
        "pose_to_reference_mm": extrinsics.getTransformationMatrix(
            False, dai.LengthUnit.MILLIMETER
        ),
        "reference": [extrinsics.toDeviceId, extrinsics.toCameraSocket.name],
    }


def native_annotations(frame, objects):
    message = dai.ImgAnnotations()
    annotation = dai.ImgAnnotation()
    width, height = frame.getWidth(), frame.getHeight()
    color = dai.Color()
    color.r, color.g, color.b, color.a = 0.3, 0.9, 0.45, 1
    for detected_object in objects:
        x1, y1, x2, y2 = detected_object["bbox"]
        rectangle = dai.PointsAnnotation()
        rectangle.type = dai.PointsAnnotationType.LINE_LOOP
        rectangle.outlineColor = color
        rectangle.thickness = 2
        rectangle.points = dai.VectorPoint2f(
            [
                dai.Point2f(float(x / width), float(y / height), True)
                for x, y in ((x1, y1), (x2, y1), (x2, y2), (x1, y2))
            ]
        )
        annotation.points.append(rectangle)
        dimensions = dimension_label(detected_object)
        text = dai.TextAnnotation()
        text.position = dai.Point2f(
            float(x1 / width), float(max(0, y1 - 30) / height), True
        )
        text.text = f"ID {detected_object['track_id']} | {dimensions}"
        text.textColor = color
        background = dai.Color()
        background.r, background.g, background.b, background.a = 0.03, 0.05, 0.07, 0.85
        text.backgroundColor = background
        text.fontSize = 24
        annotation.texts.append(text)
    message.annotations = dai.VectorImgAnnotation([annotation])
    message.setBufferMetadataFrom(frame)
    message.setTransformation(frame.getTransformation())
    return message


def dimension_label(detected_object):
    values = detected_object["dimensions_mm"]
    if not values:
        return detected_object["status"]
    return (
        " x ".join(
            f"{name}: {'?' if value is None else round(value)}"
            for name, value in zip(("L", "W", "H"), values)
        )
        + " mm"
    )
