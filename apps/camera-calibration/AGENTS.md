# Camera Calibration App — Agent Notes

## Architecture

- **Backend** (`main.py`, `utils/`): DepthAI v3 pipeline streaming all connected color/mono cameras at 640px live preview (`live_sync`). Full-resolution frames sync on-device at a lower rate using an integer sensor-frame stride. A gate sends one synchronized group per capture request, and the host keeps only the latest pending preview while saving.
- **State machine** (`utils/session.py`): 4 phases (`setup` -> `capture` -> `processing` -> `results`). Lock order is always `Session._lock` -> `CaptureNode._lock`.
- **Services** include live depth verification for Results. The host rectifies synchronized previews using the new rig and feeds the device's standard `StereoDepth` node. ROI depth uses the returned disparity and calibrated focal length and baseline. Saving runs in a worker so state and verification requests can continue.
- **Autofocus settle & lock** (`utils/capture_node.py`): `start_af_measure()` sends `AutoFocusMode.AUTO` + `setAutoFocusTrigger()`, monitors `ImgFrame.getLensPosition()` until stable within ±1 step for 1.1 s (or 5 s timeout), locks `setManualFocus(pos)`, and updates `Session._board`.
- **ChArUco compatibility** (`utils/charuco.py`): Uses `setLegacyPattern(True)` so OpenCV 4.10 matches all `depthai/calibrate.py` boards (including even-row boards like `11x8`, `22x12`).
- **Frontend** (`frontend/src/`): Shared `AppShell` + Luxonis UI components (`@luxonis/ui-components`), conforming to `scripts/check_frontends.py`. When `target.mode === 'screen'`, `CaptureStep` renders the ChArUco target full-stage with all live camera streams in a bottom strip.

## Validation

- Backend math & detector self-checks:
  - `python3 -m utils.charuco`
  - `python3 -m utils.guidance`
  - `python3 -m utils.camera_calibration`
  - `python3 -m unittest -v test_board_config test_depth_verification`
- Frontend conformance, lint & build:
  - `python3 ../../scripts/check_frontends.py`
  - `cd frontend && npm ci && npm run lint && npm run build`
