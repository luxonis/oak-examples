//! visloc-rs VIO + sparse mapper behind a stdin/stdout pipe.
//!
//! Derived from visloc-rs `examples/oak4_live.rs` (MIT OR Apache-2.0, see
//! LICENSE-MIT and LICENSE-APACHE next to this file) via the visloc adapter in
//! luxonis/oak4-ffc-drone-kit. Built as a visloc-basalt example against the
//! pinned visloc-rs revision; see build.sh.
//!
//! Input, per frame: one JSON header line, then `cameras` GRAY8 640x400 images
//! (undistorted, pinhole). Output, per frame: one JSON line with the IMU pose
//! in the visloc world frame, tracked cam0 features and mapper statistics.
//! Landmarks are included only when the mapper has ingested a new packet.
use nalgebra::{Point3, Quaternion, UnitQuaternion, Vector3};
use serde_json::{json, Value};
use std::collections::BTreeMap;
use std::{
    io::{self, BufRead, Read, Write},
    path::PathBuf,
    sync::{mpsc, Arc, Mutex},
    thread,
    time::Instant,
};
use visloc_basalt::{
    config::BasaltConfig,
    independent_rig::{IndependentRigVioAdapter, RigSensorFrame},
    mapper_online::{OnlineMapperConfig, OnlineNfrMapper, SentImageFilter},
    vio::MargData,
    BasaltCalibration, BasaltVioEstimatorAdapter, EurocSensorFrame, ImuSample, RawU16Image,
};
use visloc_core::geometry::SE3;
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
    let first_id = if let Some(path) = std::env::var_os("OAK4_MAP_PATH") {
        mapper.enable_persistence(
            std::path::Path::new(&path),
            &std::fs::read_to_string(&args[1])?,
        )?
    } else {
        0
    };
    let stats = Arc::new(Mutex::new(
        json!({"packets":0,"keyframes":0,"loop_pairs":0,"errors":0}),
    ));
    let shared = stats.clone();
    let (tx, rx) = mpsc::sync_channel::<MargData>(8);
    let worker = thread::spawn(move || {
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
                let a = reference.pose;
                raw_poses.insert(
                    reference.frame_id,
                    SE3::new(
                        UnitQuaternion::from_quaternion(Quaternion::new(a[3], a[4], a[5], a[6])),
                        Vector3::new(a[0], a[1], a[2]),
                    ),
                );
            }
            let result = mapper.ingest_packet(&mut packet, None);
            let m = mapper.inner();
            let memory = json!({"poses":m.frame_poses.len(),"images":m.feature_corners.len(),"raw_image_bytes":mapper.retained_image_bytes(),"heap":m.approx_heap_breakdown(),"persistent":mapper.persistent_stats(),"optimizer_triggers":mapper.total_optimize_triggers(),"optimizer_passes":mapper.total_optimize_passes()});
            let mut s = shared.lock().unwrap();
            s["memory"] = memory;
            if result.is_ok() {
                s["timestamp_ns"] = json!(stamp);
                // Only a completed solve establishes a global correction. New
                // incremental keyframes are still raw VIO poses and would reset
                // the correction to identity if selected as the reference.
                if result.as_ref().is_ok_and(|r| r.optimize_merge.is_some()) {
                    if let Some((id, correction)) =
                        optimized_correction(&before, &m.frame_poses, &raw_poses)
                    {
                        s["correction"] = pose_json(&correction);
                        s["correction_timestamp_ns"] = json!(stamp);
                        s["correction_reference_frame"] = json!(id);
                    } else if s.get("correction").is_none() {
                        s["correction"] = pose_json(&SE3::identity());
                        s["correction_timestamp_ns"] = json!(stamp);
                    }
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
        let report = mapper.finalize().map_err(|e| e.to_string())?;
        // Short recordings may reach their first optimization only at shutdown.
        // Export poses and landmarks from this same solved state, not a stale
        // asynchronous live snapshot or a globally shifted VIO trail.
        if let Some(path) = std::env::var_os("OAK4_MAP_PATH") {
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
            let final_path = PathBuf::from(path).with_extension("final.json");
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
        Ok::<_, String>(report)
    });
    let mut sent = SentImageFilter::new();
    let mut input = io::stdin().lock();
    let mut stdout = io::stdout().lock();
    let mut id = first_id;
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
        let frame = RigSensorFrame {
            frame_id: id,
            timestamp_ns: h["timestamp_ns"].as_i64().ok_or("missing timestamp")?,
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
        adapter.estimator().stream.phase_log.clear();
        adapter.estimator().stream.window.frame_ids.clear();
        let start = Instant::now();
        let output = adapter.process(frame)?;
        let vio_ms = start.elapsed().as_secs_f64() * 1000.;
        let p = &output.estimator.state.imu_to_world;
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
        if output.estimator.marg_data.is_mapper_packet() {
            let mut packet = output.estimator.marg_data;
            sent.strip_window(&mut packet);
            tx.send(packet)?;
        }
        let memory = std::fs::read_to_string("/proc/self/status")
            .unwrap_or_default()
            .lines()
            .filter(|l| {
                l.starts_with("VmRSS:") || l.starts_with("VmSwap:") || l.starts_with("VmHWM:")
            })
            .map(str::to_owned)
            .collect::<Vec<_>>();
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
        let result = json!({"pose":pose_json(p),"active_state_count":output.estimator.active_state_count,"connected_cam0":output.estimator.connected_cam0,"imu_fallback":output.estimator.imu_integration_fallback,"memory":memory,"frame":id,"timestamp_ns":h["timestamp_ns"],"position":pose,"features":features,"observations_per_camera":observations_per_camera,"frontend":stereo,"vio_ms":vio_ms,"processing_ms":start.elapsed().as_secs_f64()*1000.,"mapper":mapper_stats});
        writeln!(stdout, "{}", result)?;
        stdout.flush()?;
        id += 1;
    }
    drop(tx);
    worker.join().map_err(|_| "mapper worker panicked")??;
    Ok(())
}

fn pose_json(p: &SE3) -> Value {
    let q = p.rotation.quaternion();
    json!({"position":[p.translation.x,p.translation.y,p.translation.z],"quaternion_xyzw":[q.i,q.j,q.k,q.w]})
}

// Ignore newly inserted poses: the background optimizer never saw them.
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
}
