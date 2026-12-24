"""Turn Dynamic Calibration's comparison of the current and solved calibration into a verdict."""

import math

import depthai as dai

GOOD_ROTATION_DEG = 0.05
IMPROVABLE_ROTATION_DEG = 0.15


def rotation_class(rotation_deg: float):
    if rotation_deg < GOOD_ROTATION_DEG:
        return "good"
    if rotation_deg < IMPROVABLE_ROTATION_DEG:
        return "can_be_improved"
    return "needs_recalibration"


def summarize(difference: dai.CalibrationQualityData):
    """Summarize rotation changes per camera pair and Sampson errors.

    Rotation about the vertical (y) axis mostly affects depth accuracy; rotation
    about x or z mostly affects how much of the depth map is filled.
    """
    pairs = [
        {
            "cameras": [first.name, second.name],
            "rotation": {"x": rotation[0], "y": rotation[1], "z": rotation[2]},
            "magnitude": math.sqrt(sum(value * value for value in rotation)),
        }
        for (first, second), rotation in difference.pairwiseRotationDifference.items()
    ]
    maximum = max((pair["magnitude"] for pair in pairs), default=0.0)
    improvements = []
    if any(
        rotation_class(abs(pair["rotation"][axis])) != "good"
        for pair in pairs
        for axis in ("x", "z")
    ):
        improvements.append("fill_rate")
    if any(rotation_class(abs(pair["rotation"]["y"])) != "good" for pair in pairs):
        improvements.append("accuracy")
    return {
        "quality": rotation_class(maximum),
        "maxRotationDeg": maximum,
        "pairs": pairs,
        "improvements": improvements,
        "sampsonErrorCurrent": difference.sampsonErrorCurrent,
        "sampsonErrorNew": difference.sampsonErrorNew,
    }
