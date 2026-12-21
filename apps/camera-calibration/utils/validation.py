"""Calibration quality checks: old vs. new comparison, baseline sanity, epipolar error.

Pure OpenCV/numpy (no depthai).
"""

from dataclasses import asdict
from itertools import combinations
from typing import List, Optional, Tuple

import cv2
import numpy as np

from .camera_calibration import CameraCalib, Rig, common, normalize, project, transform
from .charuco import BoardSpec, Detection, Observations, make_board, object_points

MAX_EPIPOLAR_PX = 0.8
GRID = 12


def _max_rms(height: int) -> float:
    return max(1.0, height / 720.0)


def board_pose(calib: CameraCalib, det: Detection, board) -> np.ndarray:
    """Board -> camera 4x4 pose (cm) via solvePnP on undistorted normalized corners."""
    obj = object_points(board, det.ids).reshape(-1, 1, 3).astype(np.float64)
    norm = normalize(calib, det.corners).reshape(-1, 1, 2).astype(np.float64)
    ok, rvec, tvec = cv2.solvePnP(obj, norm, np.eye(3), np.zeros(5))
    if not ok:
        raise ValueError("solvePnP failed")
    R, _ = cv2.Rodrigues(rvec)
    T = np.eye(4)
    T[:3, :3], T[:3, 3] = R, tvec.reshape(3)
    return T


def camera_rms(calib: CameraCalib, dets: List[Detection], board) -> float:
    """Reprojection RMS (px) over all detected corners for one camera."""
    sq = []
    for det in dets:
        try:
            pose = board_pose(calib, det, board)
        except ValueError:
            continue
        X = object_points(board, det.ids) @ pose[:3, :3].T + pose[:3, 3]
        sq.append(np.sum((project(calib, X) - det.corners) ** 2, axis=1))
    if not sq:
        return float("inf")
    return float(np.sqrt(np.mean(np.concatenate(sq))))


def cross_reprojection(
    rig: Rig, a: str, b: str, obs: Observations, board
) -> Optional[Tuple[float, int]]:
    """Reproject board corners solved in camera `a` into camera `b` via rig extrinsics."""
    T = transform(rig, a, b)
    if T is None or a not in rig.cameras or b not in rig.cameras:
        return None
    sq = []
    for key in obs.get(a, {}).keys() & obs.get(b, {}).keys():
        ids, ca, cb = common(obs[a][key], obs[b][key])
        if len(ids) < 6:
            continue
        try:
            pose = T @ board_pose(rig.cameras[a], Detection(ca, ids, obs[a][key].size), board)
        except ValueError:
            continue
        X = object_points(board, ids) @ pose[:3, :3].T + pose[:3, 3]
        sq.append(np.sum((project(rig.cameras[b], X) - cb) ** 2, axis=1))
    if not sq:
        return None
    return float(np.sqrt(np.mean(np.concatenate(sq)))), len(sq)


def epipolar_error(rig: Rig, left: str, right: str, obs: Observations, board) -> Optional[float]:
    """Mean row (or column for vertical baseline) offset of matching rectified corners, px."""
    T = transform(rig, left, right)
    if rig.rectification is None or T is None or left not in rig.cameras or right not in rig.cameras:
        return None
    axis = 1 if abs(T[0, 3]) >= abs(T[1, 3]) else 0
    cl, cr = rig.cameras[left], rig.cameras[right]
    diffs = []
    for key in obs.get(left, {}).keys() & obs.get(right, {}).keys():
        _, pl, pr = common(obs[left][key], obs[right][key])
        nl = normalize(cl, pl, rig.rectification[0])
        nr = normalize(cr, pr, rig.rectification[1])
        diffs.append(np.abs(nl[:, axis] - nr[:, axis]))
    if not diffs:
        return None
    return float(np.mean(np.concatenate(diffs)) * np.mean([cl.K[0, 0], cr.K[0, 0]]))


def _coverage(dets: List[Detection]) -> float:
    cells = set()
    for d in dets:
        w, h = d.size
        cells |= set(
            zip(
                (d.corners[:, 0] * GRID / w).astype(int).tolist(),
                (d.corners[:, 1] * GRID / h).astype(int).tolist(),
            )
        )
    return len(cells) / (GRID**2)


def _spec_translation(board_cfg: dict, a: str, b: str) -> Optional[np.ndarray]:
    cam_a = board_cfg["cameras"].get(a, {})
    ext_a = cam_a.get("extrinsics", {})
    if ext_a.get("to_cam") == b and "specTranslation" in ext_a:
        st = ext_a["specTranslation"]
        return np.array([float(st.get("x", 0.0)), float(st.get("y", 0.0)), float(st.get("z", 0.0))])
    cam_b = board_cfg["cameras"].get(b, {})
    ext_b = cam_b.get("extrinsics", {})
    if ext_b.get("to_cam") == a and "specTranslation" in ext_b:
        st = ext_b["specTranslation"]
        return -np.array([float(st.get("x", 0.0)), float(st.get("y", 0.0)), float(st.get("z", 0.0))])
    return None


def report(
    new: Rig,
    old: Optional[Rig],
    board_cfg: dict,
    obs: Observations,
    spec: BoardSpec,
) -> dict:
    board = make_board(spec)
    problems: List[str] = []
    warnings: List[str] = []
    name = {s: c["name"] for s, c in board_cfg["cameras"].items()}

    def worse(label: str, n: Optional[float], o: Optional[float]) -> None:
        if n is not None and o is not None and n > o + 0.02:
            warnings.append(f"{label}: new {n:.2f} px is worse than stored {o:.2f} px.")

    cameras = []
    for socket, calib in new.cameras.items():
        dets = list(obs[socket].values())
        rms_new = camera_rms(calib, dets, board)
        rms_old = (
            camera_rms(old.cameras[socket], dets, board)
            if old and socket in old.cameras
            else None
        )
        limit = _max_rms(calib.size[1])
        if rms_new > limit:
            problems.append(
                f"{name[socket]}: reprojection error {rms_new:.2f} px exceeds {limit:.2f} px."
            )
        worse(f"{name[socket]} reprojection", rms_new, rms_old)
        cameras.append(
            {
                "socket": socket,
                "name": name[socket],
                "source": calib.source,
                "model": calib.model,
                "size": list(calib.size),
                "views": len(dets),
                "coverage": _coverage(dets),
                "rmsNew": rms_new,
                "rmsOld": rms_old,
            }
        )

    pairs = []
    for a, b in combinations(sorted(new.cameras), 2):
        res = cross_reprojection(new, a, b, obs, board)
        if res is None:
            continue
        o = old and cross_reprojection(old, a, b, obs, board)
        T_ab = transform(new, a, b)
        measured_cm = float(np.linalg.norm(T_ab[:3, 3])) if T_ab is not None else None
        spec_vec = _spec_translation(board_cfg, a, b)
        spec_cm = float(np.linalg.norm(spec_vec)) if spec_vec is not None and np.linalg.norm(spec_vec) > 0 else None

        limit = 2.0 * max(
            _max_rms(new.cameras[a].size[1]), _max_rms(new.cameras[b].size[1])
        )
        if res[0] > limit:
            problems.append(
                f"{name[a]} -> {name[b]}: cross-camera error {res[0]:.2f} px exceeds {limit:.2f} px."
            )
        if spec_vec is not None and spec_cm is not None and T_ab is not None:
            t_vec = T_ab[:3, 3]
            if abs(measured_cm - spec_cm) > max(0.5, 0.2 * spec_cm) or float(np.dot(t_vec, spec_vec)) <= 0:
                warnings.append(
                    f"{name[a]} -> {name[b]}: measured baseline {measured_cm:.2f} cm disagrees with board spec {spec_cm:.2f} cm."
                )
        worse(f"{name[a]} -> {name[b]}", res[0], o and o[0])
        pairs.append(
            {
                "from": a,
                "to": b,
                "views": res[1],
                "newPx": res[0],
                "oldPx": o[0] if o else None,
                "baselineCm": measured_cm,
                "specBaselineCm": spec_cm,
            }
        )

    stereo = None
    cfg = board_cfg.get("stereo_config")
    ep_new = cfg and epipolar_error(new, cfg["left_cam"], cfg["right_cam"], obs, board)
    if ep_new is not None:
        ep_old = old and epipolar_error(old, cfg["left_cam"], cfg["right_cam"], obs, board)
        if ep_new > MAX_EPIPOLAR_PX:
            problems.append(
                f"Stereo epipolar error {ep_new:.2f} px exceeds {MAX_EPIPOLAR_PX} px."
            )
        worse("Stereo epipolar", ep_new, ep_old)
        stereo = {
            "left": cfg["left_cam"],
            "right": cfg["right_cam"],
            "epipolarNew": ep_new,
            "epipolarOld": ep_old,
        }

    return {
        "cameras": cameras,
        "pairs": pairs,
        "stereo": stereo,
        "problems": problems,
        "warnings": warnings,
        "charuco": asdict(spec),
        "rig": {
            "cameras": {
                s: {
                    "K": c.K.tolist(),
                    "dist": c.dist.tolist(),
                    "model": c.model,
                    "size": list(c.size),
                    "source": c.source,
                }
                for s, c in new.cameras.items()
            },
            "extrinsics": {f"{a}-{b}": T.tolist() for (a, b), T in new.extrinsics.items()},
        },
    }
