"""Group cameras whose views overlap, so Dynamic Calibration can solve each group.

Sample points on a grid at several depths are unprojected from one camera and
projected into another through the stored calibration. The share of points that
land inside the other image is the overlap score.
"""

import logging
from itertools import combinations, permutations
from typing import Optional

import depthai as dai

from .calibration_graph import MissingCalibrationLink, for_sockets, get_transform

logger = logging.getLogger(__name__)

MINIMUM_GROUP_OVERLAP = 0.1
SAMPLE_DEPTHS_CM = (50.0, 100.0, 300.0, 1000.0)
SAMPLE_COLUMNS = 7
SAMPLE_ROWS = 5


class OverlapPlanner:
    def __init__(
        self,
        calibration: dai.CalibrationHandler,
        resolutions: dict[dai.CameraBoardSocket, tuple[int, int]],
    ) -> None:
        self._calibration = calibration
        self._resolutions = resolutions

    def get_groups(self, sockets: list[dai.CameraBoardSocket]):
        """Split `sockets` into overlapping groups, each ordered by its best adjacent overlap."""
        scores = self._get_overlap_scores(sockets)
        adjacency = {socket: set() for socket in sockets}
        for pair, score in scores.items():
            if score < MINIMUM_GROUP_OVERLAP:
                continue
            first, second = pair
            adjacency[first].add(second)
            adjacency[second].add(first)
        groups = []
        remaining = set(sockets)
        while remaining:
            first = next(socket for socket in sockets if socket in remaining)
            remaining.remove(first)
            group = []
            pending = [first]
            while pending:
                socket = pending.pop()
                group.append(socket)
                for neighbour in adjacency[socket] & remaining:
                    remaining.remove(neighbour)
                    pending.append(neighbour)
            ordered = [socket for socket in sockets if socket in group]
            groups.append(_order_by_adjacent_overlap(ordered, scores))
        return groups

    def get_best_stereo_pair(
        self, pairs: list[tuple[dai.CameraBoardSocket, dai.CameraBoardSocket]]
    ):
        """Prefer the pair with the largest overlap, then the longest baseline."""
        return max(pairs, key=self._get_stereo_pair_score)

    def get_overlap_score(
        self, first: dai.CameraBoardSocket, second: dai.CameraBoardSocket
    ):
        return min(
            self._get_directional_overlap(first, second),
            self._get_directional_overlap(second, first),
        )

    def _get_overlap_scores(self, sockets: list[dai.CameraBoardSocket]):
        scores: dict[frozenset[dai.CameraBoardSocket], float] = {}
        for first, second in combinations(sockets, 2):
            try:
                scores[frozenset((first, second))] = self.get_overlap_score(
                    first, second
                )
            except MissingCalibrationLink as error:
                logger.info(
                    "%s and %s are not linked by calibration: %s",
                    first.name,
                    second.name,
                    error,
                )
        return scores

    def _get_stereo_pair_score(
        self, pair: tuple[dai.CameraBoardSocket, dai.CameraBoardSocket]
    ):
        transform = self._get_transform(*pair)
        baseline = sum(transform[row][3] ** 2 for row in range(3)) ** 0.5
        return self.get_overlap_score(*pair), baseline

    def _get_directional_overlap(
        self, source: dai.CameraBoardSocket, destination: dai.CameraBoardSocket
    ):
        transform = self._get_transform(source, destination)
        destination_intrinsics = self._get_intrinsics(destination)
        points = self._get_sample_points(source)
        visible = sum(
            self._is_visible(point, transform, destination, destination_intrinsics)
            for point in points
        )
        return visible / len(points)

    def _get_transform(
        self, source: dai.CameraBoardSocket, destination: dai.CameraBoardSocket
    ):
        return get_transform(
            for_sockets(self._calibration, {source, destination}), source, destination
        )

    def _get_intrinsics(self, socket: dai.CameraBoardSocket):
        return self._calibration.getCameraIntrinsics(socket, *self._resolutions[socket])

    def _get_sample_points(self, socket: dai.CameraBoardSocket):
        width, height = self._resolutions[socket]
        intrinsics = self._get_intrinsics(socket)
        return [
            _unproject(
                width * (column + 0.5) / SAMPLE_COLUMNS,
                height * (row + 0.5) / SAMPLE_ROWS,
                depth,
                intrinsics,
            )
            for depth in SAMPLE_DEPTHS_CM
            for row in range(SAMPLE_ROWS)
            for column in range(SAMPLE_COLUMNS)
        ]

    def _is_visible(
        self,
        point: tuple[float, float, float],
        transform: list[list[float]],
        socket: dai.CameraBoardSocket,
        intrinsics: list[list[float]],
    ):
        pixel = _project(point, transform, intrinsics)
        width, height = self._resolutions[socket]
        return pixel is not None and 0 <= pixel[0] < width and 0 <= pixel[1] < height


def _order_by_adjacent_overlap(
    sockets: list[dai.CameraBoardSocket],
    scores: dict[frozenset[dai.CameraBoardSocket], float],
):
    if len(sockets) < 3:
        return sockets
    order = {socket: index for index, socket in enumerate(sockets)}

    def score(path: tuple[dai.CameraBoardSocket, ...]):
        adjacent = [scores.get(frozenset(pair), 0.0) for pair in zip(path, path[1:])]
        return min(adjacent), sum(adjacent), tuple(-order[socket] for socket in path)

    return list(max(permutations(sockets), key=score))


def _unproject(u: float, v: float, depth: float, intrinsics: list[list[float]]):
    return (
        (u - intrinsics[0][2]) * depth / intrinsics[0][0],
        (v - intrinsics[1][2]) * depth / intrinsics[1][1],
        depth,
    )


def _project(
    point: tuple[float, float, float],
    transform: list[list[float]],
    intrinsics: list[list[float]],
) -> Optional[tuple[float, float]]:
    transformed = [
        sum(transform[row][column] * point[column] for column in range(3))
        + transform[row][3]
        for row in range(3)
    ]
    if transformed[2] <= 0:
        return None
    return (
        intrinsics[0][0] * transformed[0] / transformed[2] + intrinsics[0][2],
        intrinsics[1][1] * transformed[1] / transformed[2] + intrinsics[1][2],
    )
