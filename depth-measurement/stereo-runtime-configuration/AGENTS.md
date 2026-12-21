# AGENTS.md

## Summary

Tune StereoDepth and reorder host-side ImageFilters on live stereo disparity.

## Use This Example When

You need to change filter settings or order without restarting the pipeline.

## Do Not Use This Example When

You need metric depth or host-side stereo matching.

## Quick Facts

`CAM_A` provides the color preview. `CAM_B` and `CAM_C` form the stereo pair.

## Read First

- [StereoConfigController](utils/stereo_config_controller.py) handles keyboard input and the overlay.
- [FilterChain](utils/filter_chain.py) defines the available settings and filter order.

## Architecture

StereoDepth settings affect both views. The host applies ImageFilters only to `Filtered disparity`.

## Constraints

- Preserve the disparity dimensions and format across stereo updates. The temporal filter keeps buffers for the previous frame.
- Sending a new filter chain clears temporal history. Selecting a row alone should leave it intact.
- Host median filtering supports 3×3 and 5×5 kernels.

## Related Examples

- [WLS comparison](https://github.com/luxonis/oak-examples/tree/main/depth-measurement/wls-filter)
- [Host stereo matching](https://github.com/luxonis/oak-examples/tree/main/depth-measurement/stereo-on-host)

## Validation

Disable all four filters and check that matching frames have identical disparity values. On RVC2, change a stereo setting with the temporal filter active and check that the frame size stays constant.
