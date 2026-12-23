"""Build the OKVIS2-X configuration from the device calibration.

The camera intrinsics, the CAM_B -> CAM_C extrinsics and the camera-to-IMU transform all come from the
calibration stored on the device; the remaining estimator settings come from okvis/okvis2_template.yaml.
"""

import logging
import re

import depthai as dai
import numpy as np

logger = logging.getLogger(__name__)

FIT_LIMITS_DEG = (75.0, 72.5, 70.0, 67.5, 65.0, 62.5, 60.0)  # widest angle first
FIT_MAX_ERROR_PX = 0.2


def rational_to_equidistant(d, K, width, height):
    """Fit the equidistant (fisheye) model k1..k4 to an OpenCV rational model k1 k2 p1 p2 k3 k4 k5 k6.

    OKVIS cannot undistort the rational model of wide lenses, so the radial curve r(theta) is refitted with the
    same focal length and principal point over the widest angle in FIT_LIMITS_DEG that it reproduces within
    FIT_MAX_ERROR_PX. Tangential terms are dropped and must be negligible.
    Returns (k1..k4, largest fit error in pixels, largest fitted angle in degrees).
    """
    k1, k2, p1, p2, k3, k4, k5, k6 = (list(d) + [0.0] * 8)[:8]
    if max(abs(p1), abs(p2)) > 1e-3 or any(abs(v) > 1e-9 for v in list(d)[8:]):
        raise ValueError(
            "tangential or thin-prism distortion is too large for a fisheye model"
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
        # Stop where the curve leaves the image or the rational model stops being monotonic.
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
    raise ValueError(
        "the rational distortion model does not follow a fisheye curve"
        + (f" ({err_px:.2f} px error within {fov:.0f} deg of the axis)" if fov else "")
    )


def camera_in_imu_frame(
    calibration: dai.CalibrationHandler, socket: dai.CameraBoardSocket
):
    """4x4 pose of the camera in the IMU frame [m], or None when the calibration has no IMU extrinsics."""
    try:
        if int(calibration.eepromToJson()["imuExtrinsics"]["toCameraSocket"]) < 0:
            return None
        T = np.array(
            calibration.getImuToCameraExtrinsics(socket), dtype=float
        )  # IMU -> camera [cm]
    except Exception:  # noqa: BLE001 - older calibrations do not carry the field at all
        return None
    T[:3, 3] *= 0.01
    return np.linalg.inv(T)


def camera_model(calibration, socket, width, height):
    """Intrinsics and OKVIS distortion model of one camera at the given output size."""
    K = np.array(calibration.getCameraIntrinsics(socket, width, height))
    d = list(calibration.getDistortionCoefficients(socket))
    model = calibration.getDistortionModel(socket)
    note = ""
    if model == dai.CameraModel.Fisheye:
        d, dist_type = d[:4], "equidistant"
    elif model == dai.CameraModel.Perspective:
        try:
            d, err_px, fov = rational_to_equidistant(d, K, width, height)
            dist_type = "equidistant"
            note = f"rational model refitted as equidistant within {fov:.0f} deg of the axis, max error {err_px:.3f} px"
        except (
            ValueError
        ):  # an ordinary lens: OKVIS handles it in the 8-coefficient model
            d, dist_type = d[:8], "radialtangential8"
    else:
        raise RuntimeError(
            f"{socket.name}: distortion model {model} is not supported by OKVIS"
        )
    return K, d, dist_type, note


def make_config(
    template,
    calibration,
    sockets,
    width,
    height,
    use_imu=True,
    loop_closure=True,
    overrides=None,
):
    """Return (OKVIS YAML text, 4x4 pose of the first camera in the OKVIS sensor frame, use_imu).

    The sensor frame is the IMU when the calibration has camera-to-IMU extrinsics and use_imu is set,
    otherwise the first camera (vision-only).
    """
    _, rest = template.split("# additional camera parameters", 1)
    T_S_first = camera_in_imu_frame(calibration, sockets[0]) if use_imu else None
    if use_imu and T_S_first is None:
        logger.warning(
            "The device calibration has no camera-to-IMU transform: running vision-only."
        )
    imu = T_S_first is not None
    if not imu:
        T_S_first = np.eye(4)

    cameras = "%YAML:1.2\ncameras:\n"
    for socket in sockets:
        K, d, dist_type, note = camera_model(calibration, socket, width, height)
        if note:
            logger.info("%s: %s", socket.name, note)
        T = np.eye(4)
        if socket != sockets[0]:
            T = np.array(
                calibration.getCameraExtrinsics(socket, sockets[0]), dtype=float
            )  # camera -> first [cm]
            T[:3, 3] *= 0.01
        T = T_S_first @ T
        rows = ",\n        ".join(", ".join(f"{v:.9f}" for v in r) for r in T)
        cameras += (
            f"  - {{T_SC:\n       [{rows}],\n"
            f"     image_dimension: [{width}, {height}],\n"
            f"     distortion_coefficients: [{', '.join(repr(float(v)) for v in d)}],\n"
            f"     distortion_type: {dist_type},\n"
            f"     focal_length: [{float(K[0, 0])!r}, {float(K[1, 1])!r}],\n"
            f"     principal_point: [{float(K[0, 2])!r}, {float(K[1, 2])!r}],\n"
            f"     cam_model: pinhole,\n     camera_type: gray,\n     slam_use: okvis}} # {socket.name}\n\n"
        )
    text = cameras + "# additional camera parameters" + rest

    def set_key(key, value):
        nonlocal text
        match = re.search(rf"\n\s*{key}: ([^#\n]*)", text)
        if match is None:
            raise KeyError(f"{key} is not in the OKVIS template")
        value = str(value)
        if re.fullmatch(r"-?\d+", value) and re.search(r"[.eE]", match.group(1)):
            value += ".0"  # OKVIS reads real-valued settings only when they are written as reals
        text = text[: match.start(1)] + value + " " + text[match.end(1) :]

    set_key(
        "sync_cameras", "[ " + ", ".join(str(i) for i in range(len(sockets))) + " ]"
    )
    set_key("use", "true" if imu else "false")
    set_key("do_loop_closures", "true" if loop_closure else "false")
    for key, value in (
        overrides or {}
    ).items():  # any other single-line key of the template
        set_key(key, value)
    return text, T_S_first, imu
