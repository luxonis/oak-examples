"""The ChArUco boards of DepthAI's calibrate.py, as an alternative target to the AprilGrid.

Boards are OpenCV ChArUco boards with DICT_4X4_1000 markers 0.75 squares wide, in OpenCV's
legacy layout (the one before 4.6, which depthai's boards were made with; on boards with
an even number of rows the current layout finds no corners). The size the user enters is
the edge of one chessboard square.
"""

from typing import Dict, Optional, Tuple

import cv2
import numpy as np

from utils.aprilgrid import Detection, Detector

MARKER_RATIO = 0.75  # marker edge / square edge, calibrate.py's default
MIN_CORNERS = 12
# Name -> squares (columns, rows): the printed board and the monitor boards of depthai.
BOARDS: Dict[str, Tuple[int, int]] = {
    "charuco_11x8": (11, 8),
    "charuco_24inch_13x7": (13, 7),
    "charuco_28inch_15x8": (15, 8),
    "charuco_32inch_17x9": (17, 9),
    "charuco_36inch_19x11": (19, 11),
    "charuco_42inch_22x12": (22, 12),
    "charuco_50inch_27x15": (27, 15),
    "charuco_55inch_30x17": (30, 17),
    "charuco_65inch_35x20": (35, 20),
    "charuco_75inch_41x23": (41, 23),
}


def board(name: str) -> cv2.aruco.CharucoBoard:
    dictionary = cv2.aruco.getPredefinedDictionary(cv2.aruco.DICT_4X4_1000)
    charuco = cv2.aruco.CharucoBoard(BOARDS[name], 1.0, MARKER_RATIO, dictionary)
    charuco.setLegacyPattern(True)
    return charuco


def render(name: str, pixels_per_square: int = 40) -> np.ndarray:
    """The board with a white margin of half a square, for the target page."""
    columns, rows = BOARDS[name]
    margin = pixels_per_square // 2
    size = (
        columns * pixels_per_square + 2 * margin,
        rows * pixels_per_square + 2 * margin,
    )
    return board(name).generateImage(size, marginSize=margin, borderBits=1)


class CharucoDetector(Detector):
    """Finds a ChArUco board; target points are in squares."""

    def __init__(self, camera_matrix, distortion, fisheye: bool, name: str):
        super().__init__(camera_matrix, distortion, fisheye)
        charuco = board(name)
        self._board_corners = charuco.getChessboardCorners()
        self._charuco = cv2.aruco.CharucoDetector(charuco)

    def detect(self, gray: np.ndarray) -> Optional[Detection]:
        # OpenCV interpolates the chessboard corners from the markers and refines them.
        corners, ids, _, _ = self._charuco.detectBoard(gray)
        if ids is None or len(ids) < MIN_CORNERS:
            return None
        return self._fit(self._board_corners[ids.ravel()], self.undistort(corners))


if __name__ == "__main__":
    # Self-check: python3 -m utils.charuco [--write]  (--write regenerates the target images)
    import logging
    import sys
    from pathlib import Path

    folder = Path(__file__).resolve().parent.parent / "frontend" / "public" / "targets"
    for name in BOARDS:
        image, path = render(name), folder / f"{name}.webp"
        if "--write" in sys.argv:
            folder.mkdir(exist_ok=True)
            # WebP quality above 100 is lossless.
            cv2.imwrite(str(path), image, [cv2.IMWRITE_WEBP_QUALITY, 101])
        shipped = cv2.imread(str(path), cv2.IMREAD_GRAYSCALE)
        assert np.array_equal(shipped, image), f"{path}: run with --write"
    # Film boards from an angle: a wrong layout or corner numbering gives no pose or a bad one.
    camera_matrix = np.array([[800.0, 0, 640], [0, 800, 400], [0, 0, 1]])
    for name in ("charuco_11x8", "charuco_42inch_22x12"):
        columns, rows = BOARDS[name]
        square = 40
        image = render(name, square)
        # Image pixel -> board point in squares (x right, y down, z = 0, origin at the first square).
        pixel_to_board = (
            np.array(
                [[1, 0, 0.5 - square / 2], [0, 1, 0.5 - square / 2], [0, 0, square]]
            )
            / square
        )
        rotation = cv2.Rodrigues(np.array([0.35, -0.3, 0.1]))[0]
        translation = np.array([-columns / 2, -rows / 2, 1.3 * columns])
        homography = (
            camera_matrix
            @ np.column_stack([rotation[:, :2], translation])
            @ pixel_to_board
        )
        frame = cv2.warpPerspective(
            image, homography, (1280, 800), flags=cv2.INTER_AREA, borderValue=128
        )
        found = CharucoDetector(camera_matrix, np.zeros(5), False, name).detect(frame)
        corners = (columns - 1) * (rows - 1)
        assert found is not None and len(found.points) > 0.9 * corners, name
        angle = np.degrees(
            np.linalg.norm(
                cv2.Rodrigues(found.target_to_camera[:3, :3] @ rotation.T)[0]
            )
        )
        shift = np.linalg.norm(found.target_to_camera[:3, 3] - translation)
        assert angle < 0.1 and shift < 0.02 * columns / 6, (name, angle, shift)
    logging.basicConfig(level=logging.INFO)
    logging.info("charuco self-check passed")
