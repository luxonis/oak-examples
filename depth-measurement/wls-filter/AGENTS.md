# AGENTS.md

## Summary

Compare host-side OpenCV WLS and ImageFilters on the same stereo disparity frames.

## Use This Example When

You need to tune WLS against a fixed filter chain.

## Do Not Use This Example When

You need a pipeline without CPU post-processing.

## Quick Facts

Requires a calibrated stereo pair on `CAM_B` and `CAM_C` and OpenCV contrib (`ximgproc`).

## Read First

- [WLS filtering and depth conversion](utils/host_wls_filter.py)
- [Disparity units](utils/disparity_units.py)

## Architecture

Only WLS uses the rectified right image for guidance. Keep the disparity frames paired by sequence number and use one color scale for all three views.

## Constraints

- Use disparity metadata. The rectified right image can have a different resolution on RVC2 or timestamp on RVC4.
- For `CAM_C` alignment, use the disparity frame's focal length and the calibrated baseline in millimeters. Recheck the intrinsics if you change alignment or decimation.
- Recalculate the disparity scale after stereo configuration changes. RVC2 post-processing can add normalization beyond subpixel precision. Companded disparity is unsupported.
- `WLS Raw Depth` is a BGR preview. `WLS Filtered Disparity` is scaled to 8 bits for display.

## Related Examples

- [Runtime ImageFilters controls](https://github.com/luxonis/oak-examples/tree/main/depth-measurement/stereo-runtime-configuration)

## Validation

Check the depth in millimeters before colorization against a known distance. Repeat with a different subpixel precision.
