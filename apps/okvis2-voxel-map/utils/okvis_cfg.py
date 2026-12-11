"""Build an OKVIS2-X config for the stereo pair of an OAK 4 from its DepthAI calibration (numpy only)."""

import re

import numpy as np

FIT_LIMITS_DEG = (75.0, 72.5, 70.0, 67.5, 65.0, 62.5, 60.0)  # widest angle first
FIT_MAX_ERROR_PX = 0.2


def rational_to_equidistant(d, K, width, height):
    """Fit the equidistant (fisheye) model k1..k4 to an OpenCV rational model k1 k2 p1 p2 k3 k4 k5 k6.

    OKVIS cannot undistort the rational model of wide lenses at large field angles, so the radial curve
    r(theta) is refitted with the same focal length and principal point, by linear least squares over the
    angles that fall inside the image. The fit covers the widest angle in FIT_LIMITS_DEG that it reproduces
    within FIT_MAX_ERROR_PX. Tangential terms are dropped and must be negligible.
    Returns (k1..k4, largest fit error in pixels, largest fitted angle in degrees); raises RuntimeError when
    the lens does not follow a fisheye curve (a normal lens, which OKVIS handles in the rational model).
    """
    k1, k2, p1, p2, k3, k4, k5, k6 = (list(d) + [0.0] * 8)[:8]
    if max(abs(p1), abs(p2)) > 1e-3 or any(abs(v) > 1e-9 for v in list(d)[8:]):
        raise RuntimeError(
            "tangential / thin-prism / tilt distortion is too large to refit as a fisheye model"
        )
    fx, fy, cx, cy = K[0][0], K[1][1], K[0][2], K[1][2]
    r_corner = max(
        np.hypot((u - cx) / fx, (v - cy) / fy) for u in (0, width) for v in (0, height)
    )
    err_px = fov = None
    for limit in FIT_LIMITS_DEG:
        theta = np.linspace(1e-3, np.radians(limit), 3000)
        r2 = np.tan(theta) ** 2
        den = 1 + k4 * r2 + k5 * r2**2 + k6 * r2**3
        rd = np.tan(theta) * (1 + k1 * r2 + k2 * r2**2 + k3 * r2**3) / den
        bad = np.flatnonzero(
            (den <= 0) | (np.diff(rd, prepend=0.0) <= 0) | (rd > r_corner)
        )
        n = bad[0] if len(bad) else len(theta)
        if n < 100:
            continue
        theta, rd = theta[:n], rd[:n]
        A = np.stack([theta**3, theta**5, theta**7, theta**9], axis=1)
        k = np.linalg.lstsq(A, rd - theta, rcond=None)[0]
        err_px = float(np.max(np.abs(A @ k - (rd - theta))) * max(fx, fy))
        fov = float(np.degrees(theta[-1]))
        if err_px <= FIT_MAX_ERROR_PX:
            return [float(v) for v in k], err_px, fov
    raise RuntimeError(
        "the rational distortion model does not follow a fisheye curve"
        + (f" ({err_px:.2f} px error within {fov:.0f} deg of the axis)" if fov else "")
    )


def imu_from_calibration(cal, socket):
    """4x4 pose of camera `socket` in the IMU frame [m] from the IMU extrinsics flashed in the device
    calibration, or None when the calibration has none."""
    try:
        if int(cal.eepromToJson()["imuExtrinsics"]["toCameraSocket"]) < 0:
            return None
        T = np.array(
            cal.getImuToCameraExtrinsics(socket), dtype=float
        )  # IMU -> camera, cm
    except Exception:
        return None
    T[:3, 3] *= 0.01
    return np.linalg.inv(T)


def imu_pose(cal, socket, mode):
    """Camera-to-IMU pose for make_config and a word on it for the log.

    mode "auto": the IMU extrinsics of the device calibration, or None (vision-only SLAM) without them.
    mode "assume-aligned": the calibration's extrinsics when present, else the IMU axes taken as the axes of
    the first camera (x right, y down, z forward, as DepthAI reports the calibrated IMU outputs) with no
    lever arm. Only use it after checking that the IMU agrees with the camera on your device.
    mode "off": vision-only."""
    if mode == "off":
        return None, "off (--imu off)"
    T = imu_from_calibration(cal, socket)
    if T is not None:
        return T, "on (device calibration)"
    if mode == "assume-aligned":
        return np.eye(4), "on (assumed aligned with the left camera, no lever arm)"
    return None, "off (no camera-to-IMU transform in the device calibration)"


def make_config(template, cal, sockets, width, height, T_SC0=None, overrides=None):
    """template: OKVIS2-X config/hilti22/okvis2.yaml text. cal: dai.CalibrationHandler.
    The OKVIS sensor frame is the first camera, or the IMU when T_SC0 (the first camera in the IMU frame,
    4x4, metres) is given. Distortion: fisheye -> equidistant; perspective (rational) -> refitted as
    equidistant when it follows a fisheye curve, else radialtangential8 as it is."""
    _, rest = template.split("# additional camera parameters", 1)
    T_S_A = np.eye(4) if T_SC0 is None else np.asarray(T_SC0, dtype=float)
    cams = "%YAML:1.2\ncameras:\n"
    for s in sockets:
        K = np.array(cal.getCameraIntrinsics(s, width, height))
        d = list(cal.getDistortionCoefficients(s))
        model = str(cal.getDistortionModel(s))
        if "Fisheye" in model:
            d, dist_type = d[:4], "equidistant"
        elif "Perspective" in model:  # k1 k2 p1 p2 k3 k4 k5 k6 in both conventions
            try:
                d, _, _ = rational_to_equidistant(d, K, width, height)
                dist_type = "equidistant"
            except RuntimeError:
                d, dist_type = d[:8], "radialtangential8"
        else:
            raise RuntimeError(
                f"{s.name}: distortion model {model} is not mapped to an OKVIS model"
            )
        T = (
            np.eye(4)
            if s == sockets[0]
            else np.array(cal.getCameraExtrinsics(s, sockets[0]), dtype=float)
        )  # this camera in the first camera's frame
        T[:3, 3] *= 0.01  # cm -> m
        T = T_S_A @ T
        rows = ",\n        ".join(", ".join(f"{v:.9f}" for v in r) for r in T)
        cams += (
            f"  - {{T_SC:\n       [{rows}],\n"
            f"     image_dimension: [{width}, {height}],\n"
            f"     distortion_coefficients: [{', '.join(repr(float(v)) for v in d)}],\n"
            f"     distortion_type: {dist_type},\n"
            f"     focal_length: [{float(K[0, 0])!r}, {float(K[1, 1])!r}],\n"
            f"     principal_point: [{float(K[0, 2])!r}, {float(K[1, 2])!r}],\n"
            f"     cam_model: pinhole,\n     camera_type: gray,\n     slam_use: okvis}} # {s.name}\n\n"
        )
    txt = cams + "# additional camera parameters" + rest

    def setkey(key, value):
        nonlocal txt
        txt, n = re.subn(
            rf"(\n\s*{key}: )[^#\n]*",
            lambda m: m.group(1) + str(value) + " ",
            txt,
            count=1,
        )
        if n != 1:
            raise KeyError(key)

    setkey("sync_cameras", "[ " + ", ".join(str(i) for i in range(len(sockets))) + " ]")
    setkey("image_delay", "0.0")
    setkey("timestamp_tolerance", "0.02")
    setkey("do_extrinsics", "false")
    setkey("do_extrinsics_final_ba", "false")
    setkey("use", "true" if T_SC0 is not None else "false")
    setkey("a0", "[ 0.0, 0.0, 0.0 ]")
    setkey("g0", "[ 0.0, 0.0, 0.0 ]")
    setkey("sigma_ba", "0.3")
    setkey("sigma_bg", "0.03")
    setkey("detection_threshold", max(50.0 * width / 720.0, 18.0))
    setkey("enforce_realtime", "true")
    setkey("do_final_ba", "false")
    setkey("do_loop_closures", "true")
    for k in (
        "display_topview",
        "display_matches",
        "display_overhead",
        "enable_submapping",
    ):
        setkey(k, "false")
    for k, v in (overrides or {}).items():
        setkey(k, v)
    # The template's dense-depth camera indices belong to another rig; this example uses mono cameras only.
    return re.sub(r"\n\s*deep_stereo_indices:[^\n]*", "", txt)
