//! visloc-rs VIO, sparse mapper and map localization behind a stdin/stdout pipe.
//!
//! Derived from visloc-rs `examples/oak4_live.rs` and
//! `examples/basalt_euroc_localize_demo.rs` (MIT OR Apache-2.0, see
//! LICENSE-MIT and LICENSE-APACHE next to this file). Built as an example of
//! the visloc-rs crate at the pinned revision; see build.sh. The map files are
//! read and written by that revision's `examples/basalt_map/map_files.rs`.
//!
//! Modes, chosen by environment variables:
//!
//! - SLAM (default): VIO plus the online mapper. With `OAK4_MAP_PATH` the
//!   mapper keeps its working set in that SQLite file and bounds its memory.
//!   With `VISLOC_SAVE_MAP=DIR` instead, it keeps the whole map in memory and
//!   writes it to `DIR` as a localization map when the input ends.
//! - Localization (`VISLOC_LOCALIZE_MAP=DIR`): VIO corrected into the frame of
//!   the saved map in `DIR` by localizing cam0 images against it on a worker
//!   thread. No mapper runs.
//!
//! Input, per frame: one JSON header line, then `cameras` GRAY8 640x400 images
//! (undistorted, pinhole). Output, per frame: one JSON line with the IMU pose
//! in the VIO world frame, the IMU pose in the map frame when known, tracked
//! cam0 features and mapper or localization statistics. Mapper landmarks are
//! included only when the mapper has ingested a new packet; the saved map's
//! landmarks only in the first reply.

#[path = "basalt_map/map_files.rs"]
mod map_files;

use nalgebra::{Point3, Quaternion, UnitQuaternion, Vector3};
use serde_json::{json, Value};
use std::collections::BTreeMap;
use std::{
    io::{self, BufRead, Read, Write},
    path::{Path, PathBuf},
    sync::{mpsc, Arc, Mutex},
    thread,
    time::Instant,
};
use visloc_basalt::{
    config::BasaltConfig,
    independent_rig::{IndependentRigVioAdapter, RigSensorFrame},
    mapper::{
        compute_angles, compute_descriptors, features::detect_keypoints_mapping_with,
        localization_camera_id, orb_descriptor_to_f32,
    },
    mapper_online::{OnlineMapperConfig, OnlineNfrMapper, SentImageFilter},
    vio::MargData,
    BasaltCalibration, BasaltVioEstimatorAdapter, EurocSensorFrame, ImuSample, RawU16Image,
};
use visloc_core::geometry::{Pose, SE3};
use visloc_core::types::{Camera, LocalizationFailureReason, LocalizationResult};
use visloc_rs::localization::{
    BinaryLandmarkIndex, BinaryMatchGates, FixOutcome, OdomCorrection, OdomCorrectionConfig,
};
use visloc_rs::vision::matching::HammingMatcher;
use visloc_rs::vision::pnp::{GaussNewtonPoseRefiner, P3PGrunert};
use visloc_rs::{AllLandmarksSelector, LocalizationConfig, LocalizationPipeline, PnPRansac};

/// Localization settings: the defaults of `basalt_euroc_localize_demo --vio`.
const MIN_INLIERS: usize = 30;
const WEAK_MIN_INLIERS: usize = 15;
const PROJECTION_RADIUS_PX: f64 = 20.0;
/// How long / far after the newest fix the corrected VIO steers the
/// projection search.
const FRESH_S: f64 = 5.0;
const FRESH_M: f64 = 2.0;
/// Try every n-th frame once the correction is set, every m-th before.
const LOCALIZE_EVERY: u64 = 5;
const INITIAL_LOCALIZE_EVERY: u64 = 2;
/// Saved-map landmarks sent for display, at most.
const MAX_MAP_LANDMARKS: usize = 30000;

enum VioAdapter {
    Stereo(BasaltVioEstimatorAdapter),
    Rig(IndependentRigVioAdapter),
}
impl VioAdapter {
    fn estimator(&mut self) -> &mut visloc_basalt::vio::BasaltVioEstimator {
        match self {
            Self::Stereo(a) => &mut a.estimator,
            Self::Rig(a) => &mut a.estimator,
        }
    }
    fn process(
        &mut self,
        frame: RigSensorFrame,
    ) -> Result<visloc_basalt::BasaltAdapterOutput, String> {
        match self {
            Self::Rig(a) => a.process(frame),
            Self::Stereo(a) => {
                let mut images = frame.images.into_iter();
                a.process(EurocSensorFrame {
                    frame_id: frame.frame_id,
                    timestamp_ns: frame.timestamp_ns,
                    cam0: images.next().ok_or("missing cam0")?,
                    cam1: images.next(),
                    cam0_path: PathBuf::new(),
                    cam1_path: None,
                    imu: frame.imu,
                    initialization_imu: frame.initialization_imu,
                })
                .map_err(|e| e.to_string())
            }
        }
    }
}

fn sample(v: &Value) -> ImuSample {
    let a = v.as_array().unwrap();
    ImuSample::new(
        a[0].as_i64().unwrap(),
        Vector3::new(
            a[1].as_f64().unwrap(),
            a[2].as_f64().unwrap(),
            a[3].as_f64().unwrap(),
        ),
        Vector3::new(
            a[4].as_f64().unwrap(),
            a[5].as_f64().unwrap(),
            a[6].as_f64().unwrap(),
        ),
    )
}

type Pipeline = LocalizationPipeline<HammingMatcher, AllLandmarksSelector, PnPRansac<P3PGrunert>>;

/// A saved map and what is needed to localize one cam0 image against it.
struct Localizer {
    camera: Camera,
    camera_from_imu: SE3,
    max_points: usize,
    frontend: map_files::Frontend,
    pipeline: Pipeline,
    index: BinaryLandmarkIndex,
    gates: BinaryMatchGates,
}

/// One localization attempt.
struct Attempt {
    inliers: usize,
    keypoints: usize,
    matching: &'static str,
    latency_ms: f64,
    /// The IMU pose in the map frame, when accepted.
    map_from_imu: Option<SE3>,
    /// The pose of a localization with too few inliers for a fix, but at
    /// least `WEAK_MIN_INLIERS`.
    weak_map_from_imu: Option<SE3>,
}

impl Localizer {
    fn new(map: &map_files::SavedMap) -> Result<Self, String> {
        let camera = map
            .map
            .cameras
            .get(&localization_camera_id(0))
            .cloned()
            .ok_or("camera 0 is not in the map")?;
        let imu_from_camera = map
            .imu_from_camera
            .first()
            .cloned()
            .ok_or("map.json has no extrinsics for camera 0")?;
        let config = LocalizationConfig {
            ratio: Some(0.8),
            ransac_iterations: 1000,
            reprojection_threshold: 3.0,
            min_inliers: MIN_INLIERS,
            ..LocalizationConfig::default()
        };
        let ransac = PnPRansac {
            pose_estimator: P3PGrunert,
            pose_refiner: Some(GaussNewtonPoseRefiner::default()),
            iterations: 1000,
            reprojection_threshold: 3.0,
            seed: 7,
            early_stop_min_iterations: 0,
            early_stop_inlier_ratio: None,
            confidence: Some(0.999),
        };
        let matcher = HammingMatcher {
            max_distance: 70,
            ratio: Some(0.8),
        };
        Ok(Self {
            camera,
            camera_from_imu: imu_from_camera.inverse(),
            max_points: map.max_points,
            frontend: map.frontend,
            pipeline: LocalizationPipeline::with_pose_estimator(
                matcher,
                AllLandmarksSelector,
                ransac,
                config,
            ),
            index: BinaryLandmarkIndex::new(&map.map, &map.descriptors),
            gates: BinaryMatchGates {
                max_distance: 70,
                ratio: Some(0.8),
            },
        })
    }

    /// Localizes one image. `predicted`, the map-frame IMU pose the corrected
    /// VIO predicts for it, enables the projection search first; the
    /// map-wide search is the fallback.
    fn localize(&self, image: &RawU16Image, predicted: Option<&SE3>) -> Result<Attempt, String> {
        let started = Instant::now();
        let image = self.frontend.prepare(image);
        let corners =
            detect_keypoints_mapping_with(&image, self.max_points, self.frontend.quality_level());
        let angles = compute_angles(&image, &corners, true);
        let descriptors = compute_descriptors(&image, &corners, &angles)
            .map_err(|e| e.to_string())?
            .iter()
            .map(orb_descriptor_to_f32)
            .collect::<Vec<_>>();
        let packed = self.index.pack_query(&descriptors);
        let projected = predicted.map(|map_from_imu| {
            let prior = Pose {
                world_to_camera: self.camera_from_imu.compose(&map_from_imu.inverse()),
            };
            self.pipeline.localize_correspondences(
                &self.camera,
                self.index.match_projected(
                    &self.camera,
                    &prior,
                    &corners,
                    &packed,
                    PROJECTION_RADIUS_PX,
                    self.gates,
                ),
            )
        });
        let (result, matching) = match projected {
            Some(result) if accepted(&result) => (result, "projection"),
            _ => (
                self.pipeline.localize_correspondences(
                    &self.camera,
                    self.index.match_all(&corners, &packed, self.gates, 1),
                ),
                "global",
            ),
        };
        let to_imu = |result: &LocalizationResult| {
            result
                .pose
                .as_ref()
                .map(|pose| pose.camera_to_world().compose(&self.camera_from_imu))
        };
        let success = accepted(&result);
        let weak = !success
            && result.failure_reason == Some(LocalizationFailureReason::QualityGateFailed)
            && result.inlier_count >= WEAK_MIN_INLIERS;
        Ok(Attempt {
            inliers: result.inlier_count,
            keypoints: corners.len(),
            matching,
            latency_ms: started.elapsed().as_secs_f64() * 1e3,
            map_from_imu: if success { to_imu(&result) } else { None },
            weak_map_from_imu: if weak { to_imu(&result) } else { None },
        })
    }
}

fn accepted(result: &LocalizationResult) -> bool {
    result.success && result.pose.is_some()
}

fn outcome_name(outcome: FixOutcome, weak: bool) -> &'static str {
    match (outcome, weak) {
        (FixOutcome::Pending, false) => "pending",
        (FixOutcome::Initialized, false) => "initialized",
        (FixOutcome::Accepted, false) => "accepted",
        (FixOutcome::Rejected, _) => "rejected",
        (FixOutcome::Reset, _) => "reset",
        (FixOutcome::Pending, true) => "weak-pending",
        (FixOutcome::Initialized, true) => "weak-initialized",
        (FixOutcome::Accepted, true) => "weak-accepted",
        (FixOutcome::Unused, _) => "weak-unused",
    }
}

struct LocalizeJob {
    timestamp_ns: i64,
    odom_from_imu: SE3,
    image: RawU16Image,
    predicted: Option<SE3>,
}

/// VIO corrected into the saved map's frame: the correction, the worker that
/// localizes images and the statistics reported per frame.
struct MapCorrection {
    correction: OdomCorrection,
    jobs: mpsc::SyncSender<LocalizeJob>,
    done: mpsc::Receiver<(i64, SE3, Result<Attempt, String>)>,
    worker: thread::JoinHandle<()>,
    attempts: u64,
    outcomes: BTreeMap<&'static str, u64>,
    last: Value,
}

impl MapCorrection {
    fn start(map: map_files::SavedMap) -> Result<Self, String> {
        let localizer = Localizer::new(&map)?;
        drop(map);
        let (jobs, job_rx) = mpsc::sync_channel::<LocalizeJob>(1);
        let (done_tx, done) = mpsc::channel();
        let worker = thread::spawn(move || {
            while let Ok(job) = job_rx.recv() {
                let attempt = localizer.localize(&job.image, job.predicted.as_ref());
                if done_tx
                    .send((job.timestamp_ns, job.odom_from_imu, attempt))
                    .is_err()
                {
                    break;
                }
            }
        });
        Ok(Self {
            correction: OdomCorrection::new(OdomCorrectionConfig::default()),
            jobs,
            done,
            worker,
            attempts: 0,
            outcomes: BTreeMap::new(),
            last: Value::Null,
        })
    }

    /// Adds the fixes the worker finished since the last frame.
    fn collect(&mut self) -> Result<(), String> {
        while let Ok((timestamp_ns, odom_from_imu, attempt)) = self.done.try_recv() {
            let attempt = attempt?;
            self.attempts += 1;
            let outcome = match (&attempt.map_from_imu, &attempt.weak_map_from_imu) {
                (Some(map_from_imu), _) => outcome_name(
                    self.correction
                        .add_fix(timestamp_ns, map_from_imu, &odom_from_imu),
                    false,
                ),
                (None, Some(map_from_imu)) => outcome_name(
                    self.correction
                        .add_weak_fix(timestamp_ns, map_from_imu, &odom_from_imu),
                    true,
                ),
                (None, None) => "not localized",
            };
            *self.outcomes.entry(outcome).or_default() += 1;
            self.last = json!({"timestamp_ns":timestamp_ns,"inliers":attempt.inliers,
                "keypoints":attempt.keypoints,"matching":attempt.matching,
                "latency_ms":attempt.latency_ms,"outcome":outcome});
        }
        Ok(())
    }

    /// One frame: observe its VIO pose, add finished fixes, and hand the
    /// image to the worker when it is due and the worker is idle.
    fn frame(
        &mut self,
        index: u64,
        timestamp_ns: i64,
        odom_from_imu: &SE3,
        image: Option<RawU16Image>,
    ) -> Result<(), String> {
        self.correction
            .observe_odometry(timestamp_ns, odom_from_imu);
        self.collect()?;
        let every = if self.correction.is_set() {
            LOCALIZE_EVERY
        } else {
            INITIAL_LOCALIZE_EVERY
        };
        if let Some(image) = image.filter(|_| index % every == 0) {
            let predicted = self
                .fresh(timestamp_ns, odom_from_imu)
                .then(|| self.correction.map_from_body(odom_from_imu))
                .flatten();
            match self.jobs.try_send(LocalizeJob {
                timestamp_ns,
                odom_from_imu: odom_from_imu.clone(),
                image,
                predicted,
            }) {
                Ok(()) | Err(mpsc::TrySendError::Full(_)) => {}
                Err(mpsc::TrySendError::Disconnected(_)) => {
                    return Err("the localization worker stopped".into())
                }
            }
        }
        Ok(())
    }

    fn fresh(&self, timestamp_ns: i64, odom_from_imu: &SE3) -> bool {
        self.correction
            .last_fix()
            .is_some_and(|(fix_ns, fix_position)| {
                (timestamp_ns - fix_ns) as f64 * 1e-9 <= FRESH_S
                    && (odom_from_imu.translation - fix_position).norm() <= FRESH_M
            })
    }

    fn stats(&self, timestamp_ns: i64, odom_from_imu: &SE3) -> Value {
        let since = self.correction.last_fix().map(|(fix_ns, fix_position)| {
            (
                (timestamp_ns - fix_ns) as f64 * 1e-9,
                (odom_from_imu.translation - fix_position).norm(),
            )
        });
        json!({"correction_set":self.correction.is_set(),"attempts":self.attempts,
            "outcomes":self.outcomes,"last_attempt":self.last,
            "seconds_since_fix":since.map(|s| s.0),"metres_since_fix":since.map(|s| s.1)})
    }

    fn stop(self) {
        drop(self.jobs);
        let _ = self.worker.join();
    }
}

/// Writes the mapper's map to `dir` as a localization map, replacing an
/// older one only once the new one is complete.
fn save_localization_map(mapper: &OnlineNfrMapper, dir: &Path) -> Result<Value, String> {
    let inner = mapper.inner();
    let calibration = inner
        .calibration
        .as_ref()
        .ok_or("the mapper has no calibration")?;
    let export = inner.localization_map().map_err(|e| e.to_string())?;
    if export.map.landmarks.is_empty() {
        return Err(format!(
            "the map has no landmarks yet; not saving it to {}",
            dir.display()
        ));
    }
    let partial = dir.with_extension("partial");
    if partial.exists() {
        std::fs::remove_dir_all(&partial).map_err(|e| e.to_string())?;
    }
    let summary = map_files::save(
        &partial,
        &export,
        calibration,
        inner.feature_config.max_points,
        &map_files::Frontend::default(),
        false,
    )
    .map_err(|e| e.to_string())?;
    if dir.exists() {
        std::fs::remove_dir_all(dir).map_err(|e| e.to_string())?;
    }
    std::fs::rename(&partial, dir).map_err(|e| e.to_string())?;
    eprintln!(
        "Saved map: images={} landmarks={} observations={} -> {}",
        summary["images"],
        summary["landmarks"],
        summary["observations"],
        dir.display()
    );
    Ok(summary)
}

fn main() -> Result<(), Box<dyn std::error::Error>> {
    let args: Vec<String> = std::env::args().collect();
    let calibration = BasaltCalibration::from_json_str(&std::fs::read_to_string(&args[1])?)?;
    let mut config = BasaltConfig::from_json(&std::fs::read_to_string(&args[2])?)?;
    config
        .values
        .entry("config.vio_urgent_kf_keypoints_thresh".into())
        .or_insert(json!(0.5));
    config
        .values
        .entry("config.vio_urgent_min_frames_after_kf".into())
        .or_insert(json!(2));
    let stereo = std::env::var("VISLOC_FRONTEND").unwrap_or_else(|_| "independent".into());
    let camera_count = calibration.cameras.len();
    if stereo != "stereo" && stereo != "independent" {
        return Err("invalid VISLOC_FRONTEND".into());
    }
    if stereo == "stereo" && camera_count != 2 {
        return Err("stereo requires two cameras".into());
    }
    let localize_map = std::env::var_os("VISLOC_LOCALIZE_MAP").map(PathBuf::from);
    let save_map = std::env::var_os("VISLOC_SAVE_MAP").map(PathBuf::from);
    let map_path = std::env::var_os("OAK4_MAP_PATH").map(PathBuf::from);
    if localize_map.is_some() && (save_map.is_some() || map_path.is_some()) {
        return Err("VISLOC_LOCALIZE_MAP excludes VISLOC_SAVE_MAP and OAK4_MAP_PATH".into());
    }
    if save_map.is_some() && map_path.is_some() {
        return Err("VISLOC_SAVE_MAP keeps the map in memory; unset OAK4_MAP_PATH".into());
    }

    // Localization: load the saved map before the VIO starts.
    let mut map_landmarks = None;
    let mut localization = match &localize_map {
        Some(dir) => {
            let map = map_files::load(dir)
                .map_err(|e| format!("cannot load the map in {}: {e}", dir.display()))?;
            let camera = map
                .map
                .cameras
                .get(&localization_camera_id(0))
                .ok_or("camera 0 is not in the map")?;
            let live = &calibration.cameras[0];
            let differs = [live.fx, live.fy, live.cx, live.cy]
                .iter()
                .zip(&camera.params)
                .any(|(a, b)| (a - b).abs() > 0.01 * a.abs().max(1.0));
            if differs || camera.width != live.width || camera.height != live.height {
                return Err(format!(
                    "the map in {} was made with another camera calibration",
                    dir.display()
                )
                .into());
            }
            if map.map.landmarks.is_empty() {
                return Err(format!("the map in {} has no landmarks", dir.display()).into());
            }
            eprintln!(
                "Loaded map: images={} landmarks={} -> {}",
                map.map.keyframes.len(),
                map.map.landmarks.len(),
                dir.display()
            );
            map_landmarks = Some(json!({
                "images": map.map.keyframes.len(),
                "landmarks": map.map.landmarks.len(),
                "points": map.map.landmarks.values().take(MAX_MAP_LANDMARKS)
                    .map(|l| [l.position.x, l.position.y, l.position.z]).collect::<Vec<_>>(),
            }));
            Some(MapCorrection::start(map)?)
        }
        None => None,
    };

    let mut adapter = if stereo == "stereo" {
        VioAdapter::Stereo(BasaltVioEstimatorAdapter::from_config(
            &calibration,
            &config,
        )?)
    } else {
        VioAdapter::Rig(IndependentRigVioAdapter::new(&calibration, &config)?)
    };
    adapter.estimator().set_lean_marg_data(true);
    let geometry = calibration.clone();

    // SLAM: the mapper on a worker thread.
    let stats = Arc::new(Mutex::new(
        json!({"packets":0,"keyframes":0,"loop_pairs":0,"errors":0}),
    ));
    // world (optimized map) <- VIO world, and the VIO stamp it was set at.
    let correction = Arc::new(Mutex::new(None::<(SE3, i64)>));
    let mut first_id = 0;
    let mut mapper_channel = None;
    let mut worker = None;
    if localization.is_none() {
        let mut mapper = OnlineNfrMapper::new(
            config.mapper_config()?,
            calibration,
            config.offline_mapper_config()?,
            config.mapper_global_ba_config()?,
            OnlineMapperConfig {
                optimize_every_k: 100,
                periodic_iterations: 4,
                loop_match_max_rotation_error_deg: 30.,
                ..Default::default()
            },
        );
        if let Some(path) = &map_path {
            first_id = mapper.enable_persistence(path, &std::fs::read_to_string(&args[1])?)?;
        }
        let shared = stats.clone();
        let shared_correction = correction.clone();
        let geometry = geometry.clone();
        let map_path = map_path.clone();
        let (tx, rx) = mpsc::sync_channel::<MargData>(8);
        mapper_channel = Some(tx);
        worker = Some(thread::spawn(move || {
            let mut raw_poses = BTreeMap::<u64, SE3>::new();
            while let Ok(mut packet) = rx.recv() {
                let stamp = packet
                    .frame_poses
                    .iter()
                    .map(|p| p.timestamp_ns)
                    .chain(packet.frame_states.iter().map(|p| p.timestamp_ns))
                    .max()
                    .unwrap_or(0);
                let mut before = mapper.inner().frame_poses.clone();
                // ingest_packet merges an optimizer result, then overwrites the
                // still-active VIO window with current raw estimates. Such entries
                // are not optimized references, even when they changed this call.
                for reference in &packet.frame_poses {
                    before.remove(&reference.frame_id);
                }
                for reference in &packet.frame_states {
                    before.remove(&reference.frame_id);
                }
                for reference in &packet.frame_poses {
                    // MargData poses are [tx, ty, tz, qw, qx, qy, qz].
                    let a = reference.pose;
                    raw_poses.insert(
                        reference.frame_id,
                        SE3::new(
                            UnitQuaternion::from_quaternion(Quaternion::new(
                                a[3], a[4], a[5], a[6],
                            )),
                            Vector3::new(a[0], a[1], a[2]),
                        ),
                    );
                }
                let result = mapper.ingest_packet(&mut packet, None);
                let m = mapper.inner();
                let memory = json!({"poses":m.frame_poses.len(),"images":m.feature_corners.len(),"raw_image_bytes":mapper.retained_image_bytes(),"persistent":mapper.persistent_stats(),"optimizer_triggers":mapper.total_optimize_triggers(),"optimizer_passes":mapper.total_optimize_passes()});
                let mut s = shared.lock().unwrap();
                s["memory"] = memory;
                if result.is_ok() {
                    s["timestamp_ns"] = json!(stamp);
                    // Only a completed solve establishes a global correction. New
                    // incremental keyframes are still raw VIO poses and would reset
                    // the correction to identity if selected as the reference.
                    if result.as_ref().is_ok_and(|r| r.optimize_merge.is_some()) {
                        let mut c = shared_correction.lock().unwrap();
                        if let Some((id, found)) =
                            optimized_correction(&before, &m.frame_poses, &raw_poses)
                        {
                            *c = Some((found, stamp));
                            s["correction_reference_frame"] = json!(id);
                        } else if c.is_none() {
                            *c = Some((SE3::identity(), stamp));
                        }
                        s["corrections"] = json!(s["corrections"].as_u64().unwrap_or(0) + 1);
                    }
                    raw_poses.retain(|id, _| m.frame_poses.contains_key(id));
                    let points: Vec<_> = m
                        .lmdb
                        .landmarks
                        .values()
                        .filter_map(|lm| {
                            let p = lm.position_in_host()?;
                            let host = m.frame_poses.get(&lm.host.frame_id)?;
                            let ext = geometry.camera_to_imu(lm.host.cam_id)?;
                            let w = host.compose(ext).transform_point(&Point3::from(p));
                            Some([w.x, w.y, w.z])
                        })
                        .take(12000)
                        .collect();
                    s["landmarks"] = json!(points);
                }
                match result {
                    Ok(r) => {
                        s["packets"] = json!(s["packets"].as_u64().unwrap() + 1);
                        s["keyframes"] =
                            json!(s["keyframes"].as_u64().unwrap() + r.new_key_count as u64);
                        s["loop_pairs"] = json!(
                            s["loop_pairs"].as_u64().unwrap() + r.accepted_loop_pair_count as u64
                        );
                    }
                    Err(e) => {
                        s["errors"] = json!(s["errors"].as_u64().unwrap() + 1);
                        s["last_error"] = json!(e.to_string());
                        eprintln!("Mapper stopped: {e}");
                        break;
                    }
                }
            }
            // Save what the last background solve gave first, so a stop that
            // cuts the final optimization short still leaves a map.
            if let Some(dir) = &save_map {
                if !mapper.inner().lmdb.landmarks.is_empty() {
                    if let Err(e) = save_localization_map(&mapper, dir) {
                        eprintln!("Saving the map failed: {e}");
                    }
                }
            }
            let started = Instant::now();
            let report = mapper.finalize().map_err(|e| e.to_string())?;
            eprintln!(
                "Final optimization: {:.1} s",
                started.elapsed().as_secs_f64()
            );
            if let Some(dir) = &save_map {
                if let Err(e) = save_localization_map(&mapper, dir) {
                    eprintln!("Saving the map failed: {e}");
                }
            }
            // Short recordings may reach their first optimization only at shutdown.
            // Export poses and landmarks from this same solved state, not a stale
            // asynchronous live snapshot or a globally shifted VIO trail.
            if let Some(path) = map_path {
                let m = mapper.inner();
                let points: Vec<_> = m
                    .lmdb
                    .landmarks
                    .values()
                    .filter_map(|lm| {
                        let p = lm.position_in_host()?;
                        let host = m.frame_poses.get(&lm.host.frame_id)?;
                        let ext = geometry.camera_to_imu(lm.host.cam_id)?;
                        let w = host.compose(ext).transform_point(&Point3::from(p));
                        Some(json!({"track_id":lm.track_id,"position":[w.x,w.y,w.z],
                        "host_frame":lm.host.frame_id,"host_camera":lm.host.cam_id,
                        "observations":lm.observations.iter().map(|o| json!({
                            "frame":o.image.frame_id,"camera":o.image.cam_id,
                            "pixel":[o.pixel.x,o.pixel.y]})).collect::<Vec<_>>()}))
                    })
                    .collect();
                let final_path = path.with_extension("final.json");
                let temporary = final_path.with_extension("json.tmp");
                let export = json!({"coordinate_frame":"raw visloc world; poses are T_world_imu",
                    "poses":report.result.poses,"landmarks":points,
                    "optimizer_passes":mapper.total_optimize_passes(),
                    "trajectory_tum":report.trajectory_tum});
                std::fs::write(
                    &temporary,
                    serde_json::to_vec(&export).map_err(|e| e.to_string())?,
                )
                .map_err(|e| e.to_string())?;
                std::fs::rename(temporary, final_path).map_err(|e| e.to_string())?;
            }
            Ok::<_, String>(())
        }));
    }

    let mut sent = SentImageFilter::new();
    let mut input = io::stdin().lock();
    let mut stdout = io::stdout().lock();
    let mut id = first_id;
    let mut index = 0u64;
    let mut sent_landmarks_at = 0u64;
    loop {
        let mut line = String::new();
        if input.read_line(&mut line)? == 0 {
            break;
        }
        let h: Value = serde_json::from_str(&line)?;
        let w = h["width"].as_u64().unwrap() as usize;
        let height = h["height"].as_u64().unwrap() as usize;
        if w != 640 || height != 400 {
            return Err("Unsupported image dimensions".into());
        }
        if h["cameras"].as_u64().unwrap_or(2) != camera_count as u64 {
            return Err("wire camera count differs from calibration".into());
        }
        let mut bytes = vec![0u8; w * height * camera_count];
        input.read_exact(&mut bytes)?;
        let image = |slice: &[u8]| {
            RawU16Image::new(w, height, slice.iter().map(|&v| (v as u16) << 8).collect())
        };
        let timestamp_ns = h["timestamp_ns"].as_i64().ok_or("missing timestamp")?;
        let frame = RigSensorFrame {
            frame_id: id,
            timestamp_ns,
            images: bytes
                .chunks_exact(w * height)
                .map(image)
                .collect::<Result<Vec<_>, _>>()?,
            imu: h["imu"]
                .as_array()
                .ok_or("missing IMU")?
                .iter()
                .map(sample)
                .collect(),
            initialization_imu: h
                .get("initialization_imu")
                .filter(|v| !v.is_null())
                .map(sample),
        };
        let query_image = localization.as_ref().map(|_| frame.images[0].clone());
        adapter.estimator().stream.phase_log.clear();
        adapter.estimator().stream.window.frame_ids.clear();
        let start = Instant::now();
        let output = adapter.process(frame)?;
        let vio_ms = start.elapsed().as_secs_f64() * 1000.;
        let p = output.estimator.state.imu_to_world.clone();
        let features: Vec<_> = output
            .tracks
            .observations
            .iter()
            .filter(|o| o.camera_id == 0)
            .map(|o| [o.pixel.x, o.pixel.y])
            .collect();
        let observations_per_camera: Vec<_> = (0..camera_count)
            .map(|c| {
                output
                    .tracks
                    .observations
                    .iter()
                    .filter(|o| o.camera_id as usize == c)
                    .count()
            })
            .collect();
        let pose = [p.translation.x, p.translation.y, p.translation.z];
        if let Some(tx) = &mapper_channel {
            if output.estimator.marg_data.is_mapper_packet() {
                let mut packet = output.estimator.marg_data;
                sent.strip_window(&mut packet);
                tx.send(packet)?;
            }
        }
        let memory = std::fs::read_to_string("/proc/self/status")
            .unwrap_or_default()
            .lines()
            .filter(|l| {
                l.starts_with("VmRSS:") || l.starts_with("VmSwap:") || l.starts_with("VmHWM:")
            })
            .map(str::to_owned)
            .collect::<Vec<_>>();
        let mut result = json!({"pose":pose_json(&p),"active_state_count":output.estimator.active_state_count,"connected_cam0":output.estimator.connected_cam0,"imu_fallback":output.estimator.imu_integration_fallback,"memory":memory,"frame":id,"timestamp_ns":h["timestamp_ns"],"position":pose,"features":features,"observations_per_camera":observations_per_camera,"frontend":stereo,"vio_ms":vio_ms});
        // Localization tracks only an initialized VIO.
        let tracking = output.estimator.active_state_count > 0;
        if let Some(localization) = localization.as_mut() {
            localization.frame(index, timestamp_ns, &p, query_image.filter(|_| tracking))?;
            if let Some(map_pose) = localization.correction.map_from_body(&p) {
                result["map_pose"] = pose_json(&map_pose);
            }
            result["localization"] = localization.stats(timestamp_ns, &p);
            if let Some(landmarks) = map_landmarks.take() {
                result["map_landmarks"] = landmarks;
            }
        } else {
            // The mapper's world is the VIO world until its first correction.
            let (map_from_odom, set_at) = correction
                .lock()
                .unwrap()
                .clone()
                .map_or((SE3::identity(), None), |(c, at)| (c, Some(at)));
            result["map_pose"] = pose_json(&map_from_odom.compose(&p));
            result["correction_age_s"] = json!(set_at.map(|at| (timestamp_ns - at) as f64 * 1e-9));
            // Send landmarks only when the mapper changed, not on every frame.
            let mut mapper_stats = stats.lock().unwrap().clone();
            let packets = mapper_stats["packets"].as_u64().unwrap_or(0);
            if packets == sent_landmarks_at {
                if let Some(m) = mapper_stats.as_object_mut() {
                    m.remove("landmarks");
                }
            } else {
                sent_landmarks_at = packets;
            }
            result["mapper"] = mapper_stats;
        }
        result["processing_ms"] = json!(start.elapsed().as_secs_f64() * 1000.);
        writeln!(stdout, "{}", result)?;
        stdout.flush()?;
        id += 1;
        index += 1;
    }
    drop(mapper_channel);
    if let Some(worker) = worker {
        worker.join().map_err(|_| "mapper worker panicked")??;
    }
    if let Some(localization) = localization {
        localization.stop();
    }
    Ok(())
}

fn pose_json(p: &SE3) -> Value {
    let q = p.rotation.quaternion();
    json!({"position":[p.translation.x,p.translation.y,p.translation.z],"quaternion_xyzw":[q.i,q.j,q.k,q.w]})
}

/// The mapper's correction, `world <- VIO world`, from the newest keyframe the
/// background optimizer moved: its optimized pose times its raw VIO pose
/// inverted. Newly inserted poses are ignored; the optimizer never saw them.
fn optimized_correction(
    before: &BTreeMap<u64, SE3>,
    after: &BTreeMap<u64, SE3>,
    raw: &BTreeMap<u64, SE3>,
) -> Option<(u64, SE3)> {
    after
        .iter()
        .rev()
        .find(|(id, pose)| {
            raw.contains_key(id)
                && before.get(id).is_some_and(|old| {
                    (pose.translation - old.translation).norm() > 1e-10
                        || (pose.rotation.inverse() * old.rotation).angle() > 1e-10
                })
        })
        .map(|(id, pose)| (*id, pose.compose(&raw[id].inverse())))
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn correction_uses_optimized_reference_not_new_raw_frame() {
        let raw = BTreeMap::from([(1, SE3::identity()), (2, SE3::identity())]);
        let before = BTreeMap::from([(1, SE3::identity())]);
        let corrected = SE3::new(
            UnitQuaternion::from_euler_angles(0., 0., 0.2),
            Vector3::new(1., 2., 3.),
        );
        let after = BTreeMap::from([(1, corrected.clone()), (2, SE3::identity())]);
        let (id, correction) = optimized_correction(&before, &after, &raw).unwrap();
        assert_eq!(id, 1);
        assert!((correction.translation - corrected.translation).norm() < 1e-12);
        assert!((correction.rotation.inverse() * corrected.rotation).angle() < 1e-12);
        assert!(optimized_correction(&after, &after, &raw).is_none());
    }

    #[test]
    fn map_pose_is_correction_times_vio_pose() {
        // An optimized keyframe at x=1 whose raw VIO pose was x=0: every later
        // VIO pose moves by the same 1 m in the map frame.
        let raw = BTreeMap::from([(1, SE3::identity())]);
        let before = BTreeMap::from([(1, SE3::identity())]);
        let optimized = SE3::new(UnitQuaternion::identity(), Vector3::new(1., 0., 0.));
        let after = BTreeMap::from([(1, optimized)]);
        let (_, correction) = optimized_correction(&before, &after, &raw).unwrap();
        let later = SE3::new(UnitQuaternion::identity(), Vector3::new(0., 2., 0.));
        let map_pose = correction.compose(&later);
        assert!((map_pose.translation - Vector3::new(1., 2., 0.)).norm() < 1e-12);
    }
}
