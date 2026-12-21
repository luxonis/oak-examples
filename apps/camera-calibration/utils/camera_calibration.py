"""Camera intrinsics, extrinsics, stereo rectification, and 3D rig conversion.

Pure OpenCV/numpy (no depthai).
"""

from collections import deque
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Dict, List, Optional, Tuple

import cv2
import numpy as np

from .charuco import BoardSpec, Detection, Observations, make_board, object_points, read_gray

MIN_PAIR_SETS = 5


class CalibrationError(Exception):
    pass


@dataclass
class CameraCalib:
    K: np.ndarray
    dist: np.ndarray
    model: str  # 'perspective' | 'fisheye'
    size: Tuple[int, int]  # (w, h)
    rms: Optional[float] = None
    source: str = "calibrated"  # 'calibrated' | 'reused'


@dataclass
class Rig:
    cameras: Dict[str, CameraCalib]
    extrinsics: Dict[Tuple[str, str], np.ndarray]  # (src, dst) -> 4x4, cm, p_dst = T @ p_src
    rectification: Optional[Tuple[np.ndarray, np.ndarray]] = None  # (R_left, R_right)


def normalize(calib: CameraCalib, pts: np.ndarray, R: Optional[np.ndarray] = None) -> np.ndarray:
    """Pixels (N, 2) -> undistorted normalized coordinates (N, 2), optionally rotated by R."""
    pts = pts.reshape(-1, 1, 2).astype(np.float64)
    if calib.model == "fisheye":
        return cv2.fisheye.undistortPoints(pts, calib.K, calib.dist, R=R).reshape(-1, 2)
    term = (cv2.TERM_CRITERIA_COUNT + cv2.TERM_CRITERIA_EPS, 100, 1e-12)
    return cv2.undistortPointsIter(pts, calib.K, calib.dist, R, None, term).reshape(-1, 2)


def project(calib: CameraCalib, X: np.ndarray) -> np.ndarray:
    """Camera-frame points (N, 3) -> pixels (N, 2)."""
    X = X.reshape(-1, 1, 3).astype(np.float64)
    proj = cv2.fisheye.projectPoints if calib.model == "fisheye" else cv2.projectPoints
    return proj(X, np.zeros(3), np.zeros(3), calib.K, calib.dist)[0].reshape(-1, 2)


def scale_intrinsics(calib: CameraCalib, target_size: Tuple[int, int]) -> CameraCalib:
    """Scale stored intrinsics to `target_size` when aspect ratio matches."""
    sw, sh = calib.size
    tw, th = target_size
    if (sw, sh) == (tw, th):
        return calib
    if not np.isclose(sw / sh, tw / th, rtol=0.015):
        raise CalibrationError(
            f"Stored intrinsics resolution {sw}x{sh} does not match capture aspect ratio {tw}x{th}."
        )
    sx, sy = tw / sw, th / sh
    K = calib.K.copy()
    K[0, :] *= sx
    K[1, :] *= sy
    return CameraCalib(K, calib.dist.copy(), calib.model, target_size, calib.rms, calib.source)


def calibrate_intrinsics(dets: List[Detection], board, hfov: float, model: str) -> CameraCalib:
    if len(dets) < 3:
        raise CalibrationError(f"Only {len(dets)} usable views, 3 are needed.")
    w, h = dets[0].size
    fisheye = model == "fisheye"
    dtype = np.float64 if fisheye else np.float32
    objs = [object_points(board, d.ids).reshape(-1, 1, 3).astype(dtype) for d in dets]
    imgs = [d.corners.reshape(-1, 1, 2).astype(dtype) for d in dets]
    f = (w / 2) / np.radians(hfov / 2) if fisheye else w / (2 * np.tan(np.radians(hfov) / 2))
    K = np.array([[f, 0, w / 2], [0, f, h / 2], [0, 0, 1.0]], dtype=np.float64)
    term = (cv2.TERM_CRITERIA_EPS + cv2.TERM_CRITERIA_MAX_ITER, 1000, 1e-9)
    try:
        if fisheye:
            flags = (
                cv2.fisheye.CALIB_CHECK_COND
                | cv2.fisheye.CALIB_USE_INTRINSIC_GUESS
                | cv2.fisheye.CALIB_RECOMPUTE_EXTRINSIC
            )
            rms, K, dist, _, _ = cv2.fisheye.calibrate(
                objs, imgs, (w, h), K, np.zeros((4, 1)), flags=flags, criteria=term
            )
        else:
            flags = cv2.CALIB_USE_INTRINSIC_GUESS | cv2.CALIB_RATIONAL_MODEL
            rms, K, dist, _, _ = cv2.calibrateCamera(
                objs, imgs, (w, h), K, np.zeros(8), flags=flags, criteria=term
            )
    except cv2.error as e:
        raise CalibrationError(f"{model} calibration failed: {e.msg.strip()}") from e
    return CameraCalib(K, dist.reshape(-1), model, (w, h), float(rms), source="calibrated")


def invert_pose(T: np.ndarray) -> np.ndarray:
    inv = np.eye(4)
    inv[:3, :3] = T[:3, :3].T
    inv[:3, 3] = -T[:3, :3].T @ T[:3, 3]
    return inv


def common(a: Detection, b: Detection) -> Tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Shared corner ids and the matching pixels in a and b."""
    ids, ia, ib = np.intersect1d(a.ids, b.ids, return_indices=True)
    return ids, a.corners[ia], b.corners[ib]


def calibrate_pair(
    src: CameraCalib,
    dst: CameraCalib,
    pairs: List[Tuple[Detection, Detection]],
    board,
) -> Tuple[np.ndarray, float]:
    """Transform src -> dst (4x4, cm) and its RMS in pixels using normalized undistorted corners."""
    objs, pa, pb = [], [], []
    for a, b in pairs:
        ids, ca, cb = common(a, b)
        if len(ids) >= 6:
            objs.append(object_points(board, ids).reshape(-1, 1, 3))
            pa.append(normalize(src, ca).reshape(-1, 1, 2).astype(np.float32))
            pb.append(normalize(dst, cb).reshape(-1, 1, 2).astype(np.float32))
    if len(objs) < MIN_PAIR_SETS:
        raise CalibrationError(f"Not enough shared views ({len(objs)}/{MIN_PAIR_SETS}).")
    eye = np.eye(3)
    rms, _, _, _, _, R, T, *_ = cv2.stereoCalibrateExtended(
        objs,
        pa,
        pb,
        eye,
        np.zeros(5),
        eye,
        np.zeros(5),
        (1, 1),
        np.eye(3),
        np.zeros(3),
        flags=cv2.CALIB_FIX_INTRINSIC,
        criteria=(cv2.TERM_CRITERIA_EPS + cv2.TERM_CRITERIA_MAX_ITER, 300, 1e-12),
    )
    out = np.eye(4)
    out[:3, :3], out[:3, 3] = R, T.reshape(3)
    focal = float(np.mean([src.K[0, 0], src.K[1, 1], dst.K[0, 0], dst.K[1, 1]]))
    return out, float(rms * focal)


def transform(rig: Rig, src: str, dst: str) -> Optional[np.ndarray]:
    """Breadth-first search over extrinsics edges and their inverses (p_dst = T @ p_src)."""
    seen, queue = {src: np.eye(4)}, deque([src])
    while queue:
        cur = queue.popleft()
        for (a, b), T in rig.extrinsics.items():
            if cur == a:
                nxt, step = b, T
            elif cur == b:
                nxt, step = a, invert_pose(T)
            else:
                continue
            if nxt not in seen:
                seen[nxt] = step @ seen[cur]
                queue.append(nxt)
    return seen.get(dst)


def compute_rectification(rig: Rig, left: str, right: str) -> Optional[Tuple[np.ndarray, np.ndarray]]:
    T = transform(rig, left, right)
    if T is None or left not in rig.cameras or right not in rig.cameras:
        return None
    cl, cr = rig.cameras[left], rig.cameras[right]
    R, t = T[:3, :3], T[:3, 3]
    if cl.model == "fisheye" and cr.model == "fisheye":
        R1, R2, *_ = cv2.fisheye.stereoRectify(
            cl.K, cl.dist[:4], cr.K, cr.dist[:4], cl.size, R, t, flags=cv2.CALIB_ZERO_DISPARITY
        )
    else:
        R1, R2, *_ = cv2.stereoRectify(
            cl.K, cl.dist, cr.K, cr.dist, cl.size, R, t, flags=cv2.CALIB_ZERO_DISPARITY
        )
    return np.asarray(R1, dtype=np.float64), np.asarray(R2, dtype=np.float64)


def calibrate_rig(
    board_cfg: dict,
    obs: Observations,
    spec: BoardSpec,
    fixed_intrinsics: Optional[Dict[str, CameraCalib]] = None,
    extrinsics_only: bool = False,
    progress: Callable[[float, str], None] = lambda f, s: None,
) -> Rig:
    """Calibrate camera intrinsics (unless reused) and pairwise extrinsics for the board rig."""
    board = make_board(spec)
    cams = {
        s: c for s, c in board_cfg["cameras"].items() if c.get("enabled", True) and s in obs
    }
    if not cams:
        raise CalibrationError("No enabled cameras have detections.")

    rig = Rig({}, {})
    fixed = fixed_intrinsics or {}
    total_cams = max(len(cams), 1)
    for i, (socket, cam) in enumerate(cams.items()):
        progress(i / (2 * total_cams), f"Intrinsics: {cam['name']}")
        if not obs[socket]:
            raise CalibrationError(f"The board was not detected by {cam['name']}.")
        dets = list(obs[socket].values())
        if extrinsics_only and socket in fixed:
            scaled = scale_intrinsics(fixed[socket], dets[0].size)
            rig.cameras[socket] = CameraCalib(
                scaled.K, scaled.dist, scaled.model, scaled.size, None, source="reused"
            )
        elif extrinsics_only and not cam.get("allowMissingIntrinsics", True):
            raise CalibrationError(
                f"{cam['name']} ({socket}) has no stored intrinsics to reuse in extrinsics-only mode."
            )
        else:
            rig.cameras[socket] = calibrate_intrinsics(
                dets, board, float(cam["hfov"]), cam.get("model", "perspective")
            )

    edges = [
        (s, c["extrinsics"]["to_cam"])
        for s, c in cams.items()
        if c.get("extrinsics", {}).get("to_cam") in cams
    ]
    for i, (src, dst) in enumerate(edges):
        progress(
            0.5 + i / (2 * max(len(edges), 1)),
            f"Extrinsics: {cams[src]['name']} -> {cams[dst]['name']}",
        )
        shared = sorted(obs[src].keys() & obs[dst].keys())
        pairs = [(obs[src][k], obs[dst][k]) for k in shared]
        try:
            T, _ = calibrate_pair(rig.cameras[src], rig.cameras[dst], pairs, board)
        except CalibrationError as e:
            raise CalibrationError(
                f"{cams[src]['name']} -> {cams[dst]['name']}: {e}"
            ) from e
        rig.extrinsics[(src, dst)] = T

    stereo = board_cfg.get("stereo_config")
    if stereo and stereo.get("left_cam") in rig.cameras and stereo.get("right_cam") in rig.cameras:
        progress(0.95, "Computing stereo rectification")
        rig.rectification = compute_rectification(rig, stereo["left_cam"], stereo["right_cam"])

    return rig


def rig_to_3d(rig: Optional[Rig], board_cfg: dict, reference: Optional[str] = None) -> Optional[dict]:
    """Export camera poses (4x4, cm) in one reference camera frame for the 3D RigView.

    Pose maps camera-local points into the reference camera frame: p_ref = pose @ p_cam,
    so pose[:3, 3] is the camera optical center in the reference frame.
    """
    if rig is None or not rig.cameras:
        return None
    cams = board_cfg.get("cameras", {})
    sockets = sorted(rig.cameras.keys())
    if reference not in rig.cameras:
        stereo = board_cfg.get("stereo_config") or {}
        if stereo.get("left_cam") in rig.cameras:
            reference = stereo["left_cam"]
        elif "CAM_B" in rig.cameras:
            reference = "CAM_B"
        else:
            reference = sockets[0]
    out_cams = []
    for s in sockets:
        T = transform(rig, s, reference)
        if T is None:
            continue
        c = rig.cameras[s]
        out_cams.append(
            {
                "socket": s,
                "name": cams.get(s, {}).get("name", s),
                "pose": T.tolist(),
                "width": int(c.size[0]),
                "height": int(c.size[1]),
            }
        )
    return {"reference": reference, "cameras": out_cams}


def rectified_preview_png(
    rig: Rig,
    board_cfg: dict,
    dataset_dir: Optional[Path],
    obs: Observations,
    max_width: int = 1400,
) -> Optional[bytes]:
    """Render a side-by-side rectified stereo preview with horizontal epipolar lines."""
    stereo = board_cfg.get("stereo_config")
    if not stereo or rig.rectification is None or dataset_dir is None:
        return None
    left_s, right_s = stereo.get("left_cam"), stereo.get("right_cam")
    if left_s not in rig.cameras or right_s not in rig.cameras:
        return None
    shared = sorted(obs.get(left_s, {}).keys() & obs.get(right_s, {}).keys())
    if not shared:
        return None
    # Pick the shared view with the most common detected corners.
    best_key = max(
        shared,
        key=lambda k: len(np.intersect1d(obs[left_s][k].ids, obs[right_s][k].ids)),
    )
    lname = board_cfg["cameras"][left_s]["name"]
    rname = board_cfg["cameras"][right_s]["name"]
    lpath = next((Path(dataset_dir) / lname).glob(f"*{best_key}.png"), None)
    rpath = next((Path(dataset_dir) / rname).glob(f"*{best_key}.png"), None)
    if lpath is None or rpath is None:
        return None
    img_l = read_gray(lpath)
    img_r = read_gray(rpath)
    if img_l is None or img_r is None:
        return None

    cl, cr = rig.cameras[left_s], rig.cameras[right_s]
    R1, R2 = rig.rectification
    size = cl.size

    if cl.model == "fisheye":
        P1 = cv2.fisheye.estimateNewCameraMatrixForUndistortRectify(cl.K, cl.dist[:4], size, R1, balance=0.0)
        m1l, m2l = cv2.fisheye.initUndistortRectifyMap(cl.K, cl.dist[:4], R1, P1, size, cv2.CV_16SC2)
    else:
        m1l, m2l = cv2.initUndistortRectifyMap(cl.K, cl.dist, R1, cl.K, size, cv2.CV_16SC2)

    if cr.model == "fisheye":
        P2 = cv2.fisheye.estimateNewCameraMatrixForUndistortRectify(cr.K, cr.dist[:4], cr.size, R2, balance=0.0)
        m1r, m2r = cv2.fisheye.initUndistortRectifyMap(cr.K, cr.dist[:4], R2, P2, size, cv2.CV_16SC2)
    else:
        m1r, m2r = cv2.initUndistortRectifyMap(cr.K, cr.dist, R2, cl.K, size, cv2.CV_16SC2)

    rec_l = cv2.remap(img_l, m1l, m2l, cv2.INTER_LINEAR)
    rec_r = cv2.remap(img_r, m1r, m2r, cv2.INTER_LINEAR)
    combined = np.hstack([rec_l, rec_r])
    bgr = cv2.cvtColor(combined, cv2.COLOR_GRAY2BGR)
    if bgr.shape[1] > max_width:
        scale = max_width / bgr.shape[1]
        bgr = cv2.resize(bgr, (max_width, int(bgr.shape[0] * scale)), interpolation=cv2.INTER_AREA)

    # Draw horizontal epipolar guide lines + labels.
    h, w = bgr.shape[:2]
    step = max(32, h // 12)
    for y in range(step // 2, h, step):
        cv2.line(bgr, (0, y), (w, y), (60, 220, 80), 1, cv2.LINE_AA)
    cv2.line(bgr, (w // 2, 0), (w // 2, h), (220, 220, 220), 1)
    cv2.putText(bgr, f"{lname} (rectified)", (12, 24), cv2.FONT_HERSHEY_SIMPLEX, 0.65, (60, 220, 80), 2, cv2.LINE_AA)
    cv2.putText(bgr, f"{rname} (rectified)", (w // 2 + 12, 24), cv2.FONT_HERSHEY_SIMPLEX, 0.65, (60, 220, 80), 2, cv2.LINE_AA)

    ok, png = cv2.imencode(".png", bgr)
    return png.tobytes() if ok else None


if __name__ == "__main__":
    # Synthetic stereo rig self-check (both full and extrinsics-only).
    spec = BoardSpec(11, 8, 3.0, 2.25)
    board = make_board(spec)
    obj_all = board.getChessboardCorners().reshape(-1, 3)
    w, h = 1280, 800
    K_true = np.array([[800.0, 0, 640.0], [0, 800.0, 400.0], [0, 0, 1.0]])
    dist_true = np.array([-0.08, 0.02, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0])
    # Right camera sits 7.5 cm to the +X side of left camera: p_right = R @ p_left + t with t = [-7.5, 0, 0]
    T_lr = np.eye(4)
    T_lr[:3, 3] = np.array([-7.5, 0.0, 0.0])

    rng = np.random.default_rng(42)
    obs: Observations = {"CAM_B": {}, "CAM_C": {}}
    ids = np.arange(len(obj_all), dtype=np.int32)
    for idx in range(12):
        rvec = rng.uniform(-0.35, 0.35, size=3)
        tvec = np.array([rng.uniform(-10, 10), rng.uniform(-6, 6), rng.uniform(55, 85)])
        R_b, _ = cv2.Rodrigues(rvec)
        X_l = obj_all @ R_b.T + tvec
        X_r = X_l @ T_lr[:3, :3].T + T_lr[:3, 3]
        pl, _ = cv2.projectPoints(X_l, np.zeros(3), np.zeros(3), K_true, dist_true)
        pr, _ = cv2.projectPoints(X_r, np.zeros(3), np.zeros(3), K_true, dist_true)
        obs["CAM_B"][f"s{idx}"] = Detection(pl.reshape(-1, 2).astype(np.float32), ids, (w, h))
        obs["CAM_C"][f"s{idx}"] = Detection(pr.reshape(-1, 2).astype(np.float32), ids, (w, h))

    cfg = {
        "cameras": {
            "CAM_B": {"name": "left", "hfov": 72.0, "model": "perspective", "enabled": True,
                      "extrinsics": {"to_cam": "CAM_C", "specTranslation": {"x": -7.5, "y": 0.0, "z": 0.0}}},
            "CAM_C": {"name": "right", "hfov": 72.0, "model": "perspective", "enabled": True},
        },
        "stereo_config": {"left_cam": "CAM_B", "right_cam": "CAM_C"},
    }
    rig = calibrate_rig(cfg, obs, spec)
    T_est = rig.extrinsics[("CAM_B", "CAM_C")]
    assert np.allclose(T_est[:3, 3], T_lr[:3, 3], atol=0.05), T_est[:3, 3]
    assert rig.rectification is not None

    # Extrinsics-only mode reusing true intrinsics.
    fixed = {
        "CAM_B": CameraCalib(K_true, dist_true, "perspective", (w, h), source="reused"),
        "CAM_C": CameraCalib(K_true, dist_true, "perspective", (w, h), source="reused"),
    }
    rig_ext = calibrate_rig(cfg, obs, spec, fixed_intrinsics=fixed, extrinsics_only=True)
    assert rig_ext.cameras["CAM_B"].source == "reused"
    assert np.allclose(rig_ext.extrinsics[("CAM_B", "CAM_C")][:3, 3], T_lr[:3, 3], atol=0.05)
    r3d = rig_to_3d(rig_ext, cfg)
    assert r3d is not None and len(r3d["cameras"]) == 2
    print("camera_calibration self-check ok")
