# AGENTS.md

## Summary

Automatically segment point-cloud objects and measure length, width, and height without a neural-network object detector. This RVC4 peripheral and standalone app combines support-plane calibration, RGB tracking overlays, and saved 3D measurements.

## Use This Example When

- You need automatic point-cloud object segmentation and dimensions on a user-selected horizontal support plane.
- You need RGB boxes labelled with tracking IDs and length, width, and height.
- You need to measure objects without selecting or training a neural-network object detector.
- You need a frontend app with service controls and event-driven pipeline host nodes.

## Do Not Use This Example When

- You need persistent object identity across occlusion or cameras.
- You need RVC2, click-selected object segmentation, or point-to-point measurement.
- You need guaranteed measurement accuracy without a scene-specific evaluation.

Track confirmation needs ten consecutive observations with gaps of at most two seconds. At 0.25 FPS a track expires between captures.

## Quick Facts

- `Category:` `apps/measure-anything`
- `Shape:` `frontend`
- `Entrypoint:` [backend/src/main.py](backend/src/main.py), pipeline lifetime, services, and topic publication
- `Pipeline:` [backend/src/depthai_pipeline/init_pipeline.py](backend/src/depthai_pipeline/init_pipeline.py), all capture, calibration, measurement, encoding, and benchmark nodes
- `Host nodes:` [backend/src/depthai_pipeline/nodes.py](backend/src/depthai_pipeline/nodes.py), `MeasurementController` and `BenchmarkLogger`
- `Preview worker:` [backend/src/depthai_pipeline/preview.py](backend/src/depthai_pipeline/preview.py), calibrated overlay remapping and paired video/annotation output
- `Geometry:` [backend/src/depthai_pipeline/geometry.py](backend/src/depthai_pipeline/geometry.py) and [backend/src/depthai_pipeline/rendering.py](backend/src/depthai_pipeline/rendering.py)
- `Domain state:` [backend/src/measurement/domain.py](backend/src/measurement/domain.py), calibration lifecycle and tracking
- `Measurement history:` [backend/src/measurement/history.py](backend/src/measurement/history.py), durable snapshots and scheduling; [backend/src/measurement/storage_node.py](backend/src/measurement/storage_node.py), asynchronous writer; [backend/src/measurement/snapshot.py](backend/src/measurement/snapshot.py), public message extraction
- `Frontend:` [frontend/src/App.tsx](frontend/src/App.tsx), React and Luxonis `DepthAIContext` and `Streams`
- `Frontend hosting:` `depthai_nodes.runtime.serve_frontend` serves the static build in peripheral mode; [oakapp.toml](oakapp.toml) uses the base image's HTTPS proxy in standalone mode
- `Runs on:` RVC4 peripheral and standalone
- `Requires:` OAK4 RGB, stereo, processed accelerometer reports, Python 3.12, and Node.js 24 for the frontend build
- `Capture:` `--fps` overrides `MEASURE_ANYTHING_FPS` (0 \< FPS ≤ 30). Defaults to 2 FPS peripheral and 12 FPS standalone, with unrectified RGB 2000 × 1500 NV12 and left and right 1280 × 800 GRAY8
- `Depth:` unified `Depth.build(fps=fps)` with SDK defaults, ImageAlign to an undistorted 768 × 480 RGB branch, then native organized PointCloud
- `Topics:` `Color stream` as H.264 and `Object annotations` as native `ImgAnnotations`, in the `preview` group
- `Replay calibration:` [backend/src/util/replay.py](backend/src/util/replay.py), recorded device reference and PointCloud calibration
- `Dependencies:` [backend/requirements.txt](backend/requirements.txt). The detector uses the `measure-anything` extra. Support-plane calibration uses Open3D from `box-measurement`.

## Read First

- [backend/src/depthai_pipeline/init_pipeline.py](backend/src/depthai_pipeline/init_pipeline.py) for public node wiring and stream configuration.
- [backend/src/depthai_pipeline/nodes.py](backend/src/depthai_pipeline/nodes.py) for event handling, service commands, scene admission, and result joins.
- [backend/src/depthai_pipeline/rendering.py](backend/src/depthai_pipeline/rendering.py) and [backend/src/depthai_pipeline/geometry.py](backend/src/depthai_pipeline/geometry.py) for frame metadata, previews, and native annotations.
- [frontend/src/services.ts](frontend/src/services.ts) for the shared frontend service contract.
- [oakapp.toml](oakapp.toml) for the static frontend build and runtime dependencies.
- [README.md](README.md) for operation and scene requirements.

## Architecture

One device-backed pipeline creates every node before startup. Detector images retain the unrectified grids and native metadata. A separate RGB output is undistorted and stretched to 768 × 480 for ImageAlign's target geometry. The unified `Depth` node is built with only the FPS argument and supplies native depth to ImageAlign. Keep algorithm, model, and source resolution at SDK defaults; log the resolved algorithm/configuration in the capture profile. ImageAlign's `outputAligned` supplies RGB-aligned RAW16 depth directly to PointCloud and Host Sync. Host Sync groups aligned depth, native organized cloud, and raw images.

`read_scene` validates the depth and cloud frame identity. It zeros rows for invalid RAW16 depth or nonfinite XYZ, preserving organized layout. The controller's `calibration_cloud` output supplies that sanitized organized cloud to SupportPlaneCalibrator. The detector receives its finite nonzero rows and the aligned depth transformation so it can retain the calibrated depth rectangle independently of row count. Never derive the depth domain from the raw RGB grid. Keep the OpenCV pin consistent with the measurement extra.

`MeasurementController` is a `ThreadedHostNode`. Its blocking `MessageQueue.getAny` dispatches scene, IMU, calibration, detection, measurement, and command inputs. Service callbacks enqueue commands or read locked state snapshots. `backend/src/main.py` manages pipeline tasks, remote key input, and shutdown. In peripheral mode it serves the built frontend at `http://localhost:8082`; in standalone mode the base image serves it. It does not poll application data queues.

`SupportPlaneCalibrator` receives the organized native cloud. The controller rotates processed accelerometer specific force from RGB optical axes into the common reference, without negation. Calibration candidates retain a generation so stale selections can be rejected. Every five seconds, the controller sends public `SupportPlaneCalibrationControl.verify` and consumes `verificationOutput`. Only one verification is pending. Generation, plane, and source sequence guard stale replies. Rejection expires the selected plane, stops admission, invalidates pending previews/results, and prompts recalibration in the frontend.

The detector builds without a support plane. `--workers` / `MEASURE_ANYTHING_WORKERS` selects total streaming detection concurrency (1 inline by default on the host, 3 standalone, 2–4 persistent spawned workers). Pass the same count to the public detector and controller. Keep one detector and dimensioner, with fitting and all SDK state in the parent. The controller admits scenes after plane selection and uses an ordered ledger with two credits inline or W in parallel. Each credit stays occupied through both result halves, including failures and retired work. Keep at most the newest complete unsent scene and submit it when credit returns even if capture pauses. Detection and measurement inputs are blocking and hold the full outstanding window. Never drop an individual admitted stream.

The outer scene Sync admits cameras within half a frame period; the detector's internal Sync allows only 10 ms. Detector-only image clones receive the matched cloud's device timestamp, while preview retains original metadata. Each result must match all submitted source sequences/timestamps and the actual canonical plane before insertion. Drain complete pairs only from the admission head. Duplicates, unknown keys and mismatches fail visibly before changing state.

Recalibration and failed verification stop admission and retire outstanding records, retaining credits and already received halves until drain. Retired results cannot update tracking, preview or storage. The new plane is sent once on an empty config queue with a reserved complete scene, and admission waits asynchronously until `detector.inputConfig.getSize()` observes that update. Timeout or supersession of an in-transit config stops processing safely. Keep this queue observation; a send call or fixed sleep is insufficient. Use `MEASURE_ANYTHING_STORAGE_DIR` for isolated test history; OAK Agent storage keys are reserved.

The controller sends preview jobs to `PreviewRendererNode`, whose size-one nonblocking queue keeps the latest waiting frame. The worker emits paired native NV12 RGB and `ImgAnnotations`, retaining the color sequence, timestamps, and transformation. It drops stale-generation work before and after rendering. RGB decoding is lazy; normal RGB preview passes the original NV12 frame directly to the H.264 encoder. Candidate previews are separate JPEG still images, fetched once per candidate generation. Depth stays internal.

`BenchmarkLogger` is a host node with a timed blocking wait. It counts actual detector and dimensioner outputs and consumes the two host `BenchmarkIn` report streams. Latency spans the source point cloud timestamp to receipt by that host sink. An SDK latency sample is independent of the output count. The latest completed window per node is returned by `getMeasurementState` in `benchmarks`. It emits ten-second DEBUG summaries even while the detector waits for its first plane. Successful support-plane verification details also use DEBUG; rejected verification remains a warning. Enable these diagnostics with `--log-level DEBUG` or `MEASURE_ANYTHING_LOG_LEVEL=DEBUG`.

The React frontend uses the same Luxonis viewer, service hooks, static build pattern, and shared `AppShell` as the other apps. Keep `AppShell.tsx` and the shared `index.css` synchronized with `custom-frontend/raw-stream`; app-specific layout lives in `App.css`. Processing and tab navigation stay outside the scrolling panel content. Failed-frame explanations use `frame.failure_code` and `frame.message` in a fixed-height area shared with the healthy-frame help text. Healthy or idle frames clear the failure code. Never restore ordinary detection-count text above the tabs. `getMeasurementState` returns state without preview images. `calibrateSupportPlane` starts calibration, `selectSupportPlane` accepts `{generation, index}`, and `getSupportPlanePreview` accepts the same candidate key and returns `{jpeg}`. The base image serves the compiled frontend and proxies `/dai` to `RemoteConnection` on port 8765 in standalone mode; the peripheral frontend connects to the backend WebSocket on port 8765 directly.

`MeasurementStore` uses SQLite in `OAKAGENT_STORAGE_APP` by default. Override the directory with `MEASURE_ANYTHING_STORAGE_DIR` or the database path with `--storage`. Startup loads at most 20 summaries and the tracking ID high-water mark. `SaveScheduler` owns saved, waiting, update-requested, and busy state. The controller sends one immutable segmented-cloud reference and small metadata through `history_jobs`. `StorageHostNode` performs encoding and the transaction, then acknowledges success or failure. No further snapshot is submitted until acknowledgement, and no sequence can submit twice. Waiting IDs keep their first-seen order; evicted IDs remain marked saved for the current run.

`getMeasurements` returns cached summaries, current observations, and active-track state. `getMeasurement` reads a single detail record on the service thread. `requestMeasurementUpdate` accepts `{track_id}` while its confirmed track is retained and schedules a later measured observation. Temporary loss preserves pending updates until reacquisition or track removal. SQLite replaces the previous cloud and metadata atomically. New tracks after restart use fresh IDs rather than overwriting historical records.

`setPreviewOptions` accepts `{depth, support_plane}` booleans. The preview worker caches the calibrated raw-RGB-to-undistorted-depth remap by full delivered geometry. It requires a shared RGB optical center, selects either the public colormap output or the plane-only texture on the depth grid, and uses OpenCV remapping and masked blending. Do not restore per-frame full-cloud reprojection or raw depth resizing. The Measurements modal uses Three.js to display the cloud and cuboid in the same transformed coordinate frame.

## Constraints

- Use public `depthai_nodes.node` and `depthai_nodes.message` APIs with compatible dependency pins. Detection messages stay in one process; publish encoded video and native annotations.
- Support RVC4 peripheral and standalone mode. Keep Python 3.12, the Quay base image, `/entrypoint.sh`, `static_frontend`, `libgfortran5`, and `libegl1`.
- Keep the peripheral default at a rate supported by the host link; higher rates can delay synchronized scenes and trigger the controller watchdog. The scene sync threshold is half the configured frame period.
- Preserve CAM_A coordinates, millimeter units, calibrated transforms, and frame metadata. Keep calibration clouds organized and detector XYZ finite and nonzero. Use `measured.plane.normal` for cuboid axes.
- Keep detector images raw and unrectified. Align depth to a separate undistorted RGB branch and feed `outputAligned` directly to PointCloud.
- Replay must use recorded camera IDs and calibration. Preserve metadata when extracting NV12 stereo luma. Validate within the first recording loop to avoid timestamp drift.
- Keep the camera fixed after calibration and recalibrate after movement. Allow one calibration attempt at a time and reject stale generations.
- Candidate IDs are frame-local. Require 10 consecutive observations before showing or saving a tracking ID; distinguish current visibility from a retained track.
- Match video, annotations, overlays, and snapshots by frame identity. Keep overlays mutually exclusive, preserve NV12 layout, and avoid per-frame cloud reprojection. Decode images only when needed.
- Keep storage work off the controller thread, with one job in flight, atomic updates, 20-record retention, and durable IDs. Save only newer observations; retry initial saves automatically and updates only on request. Keep thumbnails tied to their saved revision.
- Keep missing dimensions distinct from zero and distinguish failed frames from no-fit results. Store scene evidence only under ignored `evidence/`.
- Keep benchmark sinks on the host; report capture and measurement rates separately. Latency samples include capture-to-output time. Enable IR only when supported and continue if enabling fails.
- Keep Processing outside scrolling panels and overlays in Configuration. Compute camera-to-cuboid-center distance in the frontend from saved coordinates.
- Store UI errors in `MeasurementController.last_error`. Assigning to `self.error` would hide DepthAI's `error()` logging method.

## Related Examples

- [apps/box-measurement](https://github.com/luxonis/oak-examples/tree/main/apps/box-measurement) for the static frontend, service controls, and support-plane workflow.
- [apps/onnxruntime-track-anything](https://github.com/luxonis/oak-examples/tree/main/apps/onnxruntime-track-anything) for matched H.264 video and native annotations.
- [apps/p2p-measurement](https://github.com/luxonis/oak-examples/tree/main/apps/p2p-measurement) for frontend services and pipeline host nodes.
- [apps/object-volume-measurement-3d](https://github.com/luxonis/oak-examples/tree/main/apps/object-volume-measurement-3d) for the unified Depth node.

## Validation

- In peripheral mode, build `frontend/dist`, run `python3 backend/src/main.py` on an OAK4, and open `http://localhost:8082`. Confirm live video, services, and calibration controls. Check `--device`, `--storage`, `--no-frontend`, and missing-build behavior where applicable.
- Run `oakctl app run .` on an OAK4, open its frontend, trigger support-plane calibration, inspect previews, and select the true supporting surface.
- Confirm matching H.264 RGB and native boxes with tracking IDs and dimensions. Recalibrate and verify that measurement resumes without restarting the pipeline.
- Inspect `Color stream` and `Object annotations` with oakctl. Depth is internal. Process startup alone does not validate measurement.
- Confirm INFO logs remain quiet during normal measurement. With `--log-level DEBUG`, confirm idle and active ten-second benchmark summaries for both object stages and successful plane verification details. A rejected plane must still warn at INFO configuration.
- Open a saved measurement, orbit its point cloud and cuboid, update it while visible, and confirm history survives a restart. An old ID after restart must show **Object not in frame**.
- Check both overlay toggles and matching video/annotation metadata. Leave overlays and evidence capture off for throughput observations.
- Use `--evidence evidence` to save metadata, the selected plane, RGB, overlay, and structured results locally.
- Replay a matching holistic recording by setting `DEPTHAI_REPLAY` to its `.tar` path on the backend process. The recording must contain CAM_A, CAM_B, CAM_C, IMU, and calibration. Check a decoded source frame and real measurement outputs; startup alone does not prove replay.
- Record completed live checks and their limits in the PR description. Keep local recordings and screenshots under ignored `evidence/`. Physical accuracy requires a separate reference-dimension evaluation.
