"""The 6x6 AprilGrid of Kalibr: layout, a printable image, and detection.

Tags are AprilTag 36h11 with a two-cell black border, numbered row by row from the bottom
left; the gap between tags is 0.3 tag sizes. Target coordinates: x right, y up, z towards
the viewer. The tag size is the outer edge of one black tag.
"""

from dataclasses import dataclass, replace
from typing import Optional

import cv2
import numpy as np

COLUMNS = ROWS = 6
SPACING = 0.3
CELLS = 10  # 6 payload cells plus a two-cell border on each side
# Corners of a tag, counter-clockwise from the bottom left, in tag sizes.
_TAG_CORNERS = np.array([[0, 0], [1, 0], [1, 1], [0, 1]], dtype=float)
# OpenCV stores the family turned by half a turn against the printed tags, so its first
# corner (top left in its own orientation) is the bottom right of the printed tag.
_OPENCV_TO_GRID_CORNER = [1, 0, 3, 2]
MIN_TAGS = max(COLUMNS, ROWS) + 1
OUTLIER_SIGMA = 2.0
OUTLIER_MIN = 0.2  # px
REFINE_WINDOW = 4  # px, half size of the corner search window
MAX_REFINE_MOVE = 1.2247  # px from where the pose puts a corner
BORDER = 4  # px; corners closer to the image edge are dropped


@dataclass(frozen=True)
class Detection:
    points: np.ndarray  # Nx3 target points in tag (or ChArUco square) sizes
    normalized: np.ndarray  # Nx2 undistorted image points on the plane z = 1
    target_to_camera: np.ndarray  # 4x4

    def scaled(self, tag_size: float) -> "Detection":
        """The same detection with the target in metres, for tags tag_size metres wide."""
        pose = self.target_to_camera.copy()
        pose[:3, 3] *= tag_size
        return replace(self, points=self.points * tag_size, target_to_camera=pose)


def corner_points(tag_size: float) -> np.ndarray:
    """(tags, 4, 3) corner positions in metres, indexed by tag id."""
    pitch = (1 + SPACING) * tag_size
    ids = np.arange(COLUMNS * ROWS)
    origins = np.stack([ids % COLUMNS, ids // COLUMNS], axis=1) * pitch
    xy = origins[:, None, :] + _TAG_CORNERS[None] * tag_size
    return np.concatenate([xy, np.zeros(xy.shape[:2] + (1,))], axis=2)


def _dictionary():
    return cv2.aruco.getPredefinedDictionary(cv2.aruco.DICT_APRILTAG_36h11)


def render(pixels_per_cell: int = 12) -> np.ndarray:
    """The printable grid as a white-margined grayscale image, one tag cell per pixels_per_cell."""
    tag = CELLS * pixels_per_cell
    gap = round(SPACING * tag)
    margin = tag // 2
    side = 2 * margin + COLUMNS * tag + (COLUMNS - 1) * gap
    image = np.full((side, side), 255, np.uint8)
    for tag_id in range(COLUMNS * ROWS):
        marker = cv2.aruco.generateImageMarker(_dictionary(), tag_id, tag, borderBits=2)
        column, row = tag_id % COLUMNS, tag_id // COLUMNS
        x = margin + column * (tag + gap)
        y = side - margin - tag - row * (tag + gap)  # row 0 at the bottom
        image[y : y + tag, x : x + tag] = cv2.rotate(marker, cv2.ROTATE_180)
    return image


class Detector:
    """Finds the grid in a grayscale image of a camera with known intrinsics."""

    def __init__(self, camera_matrix, distortion, fisheye: bool):
        self.camera_matrix = np.asarray(camera_matrix, dtype=float)
        self.distortion = np.asarray(distortion, dtype=float)
        self.fisheye = fisheye
        self.corners = corner_points(1.0)
        params = cv2.aruco.DetectorParameters()
        params.markerBorderBits = 2
        params.adaptiveThreshWinSizeMax = 53
        params.adaptiveThreshWinSizeStep = 10
        params.minMarkerPerimeterRate = 0.02
        params.cornerRefinementMethod = cv2.aruco.CORNER_REFINE_SUBPIX
        params.cornerRefinementWinSize = 4
        self._aruco = cv2.aruco.ArucoDetector(_dictionary(), params)

    def undistort(self, pixels: np.ndarray) -> np.ndarray:
        pixels = pixels.reshape(-1, 1, 2).astype(float)
        if self.fisheye:
            out = cv2.fisheye.undistortPoints(
                pixels, self.camera_matrix, self.distortion[:4]
            )
        else:
            out = cv2.undistortPointsIter(
                pixels,
                self.camera_matrix,
                self.distortion,
                None,
                None,
                (cv2.TERM_CRITERIA_COUNT | cv2.TERM_CRITERIA_EPS, 40, 1e-9),
            )
        return out.reshape(-1, 2)

    def distort(self, normalized: np.ndarray) -> np.ndarray:
        rays = np.column_stack([normalized, np.ones(len(normalized))]).reshape(-1, 1, 3)
        if self.fisheye:
            out = cv2.fisheye.distortPoints(
                rays[:, :, :2], self.camera_matrix, self.distortion[:4]
            )
        else:
            out, _ = cv2.projectPoints(
                rays, np.zeros(3), np.zeros(3), self.camera_matrix, self.distortion
            )
        return out.reshape(-1, 2)

    def detect(self, gray: np.ndarray) -> Optional[Detection]:
        corners, ids, _ = self._aruco.detectMarkers(gray)
        if ids is None:
            return None
        ids = ids.ravel()
        keep = [
            i
            for i, tag in enumerate(ids)
            if tag < len(self.corners) and np.sum(ids == tag) == 1
        ]
        if len(keep) < MIN_TAGS:
            return None
        points = np.concatenate(
            [self.corners[ids[i]][_OPENCV_TO_GRID_CORNER] for i in keep]
        )
        pixels = np.concatenate([corners[i].reshape(4, 2) for i in keep])
        pose = _pose(points, self.undistort(pixels))
        if pose is None:
            return None
        # Refine every corner from where the pose puts it, as the marker corners are rough.
        predicted = self.distort(_project(pose, points)).astype(np.float32)
        height, width = gray.shape
        inside = np.all(
            (predicted >= BORDER)
            & (predicted <= [width - 1 - BORDER, height - 1 - BORDER]),
            axis=1,
        )
        points, predicted = points[inside], predicted[inside]
        if len(points) < 4:
            return None
        criteria = (cv2.TERM_CRITERIA_EPS | cv2.TERM_CRITERIA_MAX_ITER, 30, 0.01)
        refined = cv2.cornerSubPix(
            gray,
            predicted.reshape(-1, 1, 2).copy(),
            (REFINE_WINDOW,) * 2,
            (-1, -1),
            criteria,
        )
        refined = refined.reshape(-1, 2)
        close = np.linalg.norm(refined - predicted, axis=1) <= MAX_REFINE_MOVE
        return self._fit(points[close], self.undistort(refined[close]))

    def _fit(self, points: np.ndarray, normalized: np.ndarray) -> Optional[Detection]:
        pose = _pose(points, normalized)
        if pose is None:
            return None
        # Drop corners that disagree with the pose (a mislocated corner of a blurred tag).
        errors = (
            np.linalg.norm(_project(pose, points) - normalized, axis=1)
            * self.camera_matrix[0, 0]
        )
        good = errors <= max(OUTLIER_MIN, errors.mean() + OUTLIER_SIGMA * errors.std())
        pose = _pose(points[good], normalized[good])
        if pose is None:
            return None
        return Detection(points[good], normalized[good], pose)


def _pose(points: np.ndarray, normalized: np.ndarray) -> Optional[np.ndarray]:
    """Target to camera from points on the plane z = 1: IPPE, both solutions refined, best kept."""
    if len(points) < 4:
        return None
    eye, best, best_error = np.eye(3), None, np.inf
    count, rvecs, tvecs, _ = cv2.solvePnPGeneric(
        points, normalized, eye, None, flags=cv2.SOLVEPNP_IPPE
    )
    for rvec, tvec in zip(rvecs[:count], tvecs[:count]):
        rvec, tvec = cv2.solvePnPRefineLM(points, normalized, eye, None, rvec, tvec)
        pose = np.eye(4)
        pose[:3, :3], pose[:3, 3] = cv2.Rodrigues(rvec)[0], tvec.ravel()
        in_camera = points @ pose[:3, :3].T + pose[:3, 3]
        if (in_camera[:, 2] <= 0).any():
            continue
        error = np.sum((_project(pose, points) - normalized) ** 2)
        if error < best_error:
            best, best_error = pose, error
    return best


def _project(pose: np.ndarray, points: np.ndarray) -> np.ndarray:
    in_camera = points @ pose[:3, :3].T + pose[:3, 3]
    return in_camera[:, :2] / in_camera[:, 2:]


if __name__ == "__main__":
    # Self-check: python3 -m utils.aprilgrid [--write]  (--write regenerates the target the frontend shows)
    import logging
    import sys
    from pathlib import Path

    target = (
        Path(__file__).resolve().parent.parent
        / "frontend"
        / "public"
        / "aprilgrid_6x6.webp"
    )
    image = render()
    if "--write" in sys.argv:
        # WebP quality above 100 is lossless.
        cv2.imwrite(str(target), image, [cv2.IMWRITE_WEBP_QUALITY, 101])
    assert np.array_equal(
        cv2.imread(str(target), cv2.IMREAD_GRAYSCALE), image
    ), "run with --write"
    # Film the grid from an angle: a wrong corner order or numbering gives no pose or a large error.
    cell, margin = 12, CELLS * 12 // 2
    pixel_to_target = np.array(
        [[1, 0, 0.5 - margin], [0, -1, image.shape[0] - margin - 0.5], [0, 0, 1]]
    ) / (CELLS * cell)
    pixel_to_target[2, 2] = 1
    camera_matrix = np.array([[800.0, 0, 640], [0, 800, 400], [0, 0, 1]])
    rotation = cv2.Rodrigues(np.array([0.3, -0.4, 0.1]))[0] @ np.diag([1.0, -1, -1])
    translation = np.array([-3.75, 2.5, 15.0])  # in tag sizes
    homography = (
        camera_matrix
        @ np.column_stack([rotation[:, :2], translation])
        @ pixel_to_target
    )
    frame = cv2.warpPerspective(
        image, homography, (1280, 800), flags=cv2.INTER_AREA, borderValue=128
    )
    found = Detector(camera_matrix, np.zeros(5), False).detect(frame)
    assert (
        found is not None and len(found.points) > 0.9 * 4 * COLUMNS * ROWS
    ), "target not found"
    angle = np.degrees(
        np.linalg.norm(cv2.Rodrigues(found.target_to_camera[:3, :3] @ rotation.T)[0])
    )
    shift = np.linalg.norm(found.target_to_camera[:3, 3] - translation)
    assert angle < 0.1 and shift < 0.02, (angle, shift)
    logging.basicConfig(level=logging.INFO)
    logging.info("aprilgrid self-check passed")
