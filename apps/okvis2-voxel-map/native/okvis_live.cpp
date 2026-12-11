// OKVIS2-X live runner for the OAK app: stereo frames and IMU samples in on stdin, poses out on stdout.
//
// Built against OKVIS2-X and distributed under its BSD 3-Clause license (see LICENSE-OKVIS2-X):
// Copyright (c) 2015, Autonomous Systems Lab / ETH Zurich
// Copyright (c) 2020, Smart Robotics Lab / Imperial College London
// Copyright (c) 2025, Mobile Robotics Lab / Technical University of Munich and ETH Zurich
//
// stdin records (little endian):
//   'F' int64 t_ns, uint32 n, n x { uint32 w, uint32 h, w*h bytes (gray8) }
//   'I' int64 t_ns, 3 x double gyro [rad/s], 3 x double accel [m/s^2]
// stdout records:
//   'S' uint64 frames_received, uint64 frames_accepted                    (about 2 per second)
//   'P' uint64 id, int64 t_ns, 3 x double p_WS, 9 x double R_WS (row major),
//       uint8 tracking quality (0 good, 1 marginal, 2 lost),
//       uint8 flags (1: keyframe, 2: recognised place / loop closure)
#include <atomic>
#include <chrono>
#include <csignal>
#include <cstdio>
#include <fstream>
#include <map>
#include <mutex>
#include <thread>

#include <boost/filesystem.hpp>
#include <glog/logging.h>

#include <okvis/ThreadedSlam.hpp>
#include <okvis/ViParametersReader.hpp>

static std::atomic_bool done(false);
static std::mutex outMutex;

static bool readAll(void* dst, size_t n) { return fread(dst, 1, n, stdin) == n; }

int main(int argc, char** argv) {
  google::InitGoogleLogging(argv[0]);
  FLAGS_stderrthreshold = 1;  // warnings and errors to stderr
  if (argc < 2) {
    LOG(ERROR) << "Usage: okvis_live config.yaml";
    return EXIT_FAILURE;
  }
  okvis::ViParametersReader reader(argv[1]);
  okvis::ViParameters parameters;
  reader.getParameters(parameters);

  boost::filesystem::path executable(argv[0]);
  const std::string vocDir = executable.remove_filename().string();
  if (!std::ifstream(vocDir + "/small_voc.yml.gz").good()) {
    LOG(ERROR) << "DBoW2 vocabulary " << vocDir << "/small_voc.yml.gz not found.";
    return EXIT_FAILURE;
  }

  okvis::ThreadedSlam estimator(parameters, vocDir);
  estimator.setBlocking(false);
  estimator.setOptimisedGraphCallback(
      [&](const okvis::State& state, const okvis::TrackingState& trackingState,
          std::shared_ptr<const okvis::AlignedMap<okvis::StateId, okvis::State>>,
          std::shared_ptr<const okvis::MapPointVector>) {
        std::lock_guard<std::mutex> lock(outMutex);
        const uint64_t id = state.id.value();
        const int64_t t = int64_t(state.timestamp.toNSec());
        const Eigen::Vector3d p = state.T_WS.r();
        const Eigen::Matrix<double, 3, 3, Eigen::RowMajor> R = state.T_WS.C();
        const uint8_t quality = uint8_t(trackingState.trackingQuality);
        const uint8_t flags =
            uint8_t((trackingState.isKeyframe ? 1 : 0) | (trackingState.recognisedPlace ? 2 : 0));
        fputc('P', stdout);
        fwrite(&id, 8, 1, stdout);
        fwrite(&t, 8, 1, stdout);
        fwrite(p.data(), 8, 3, stdout);
        fwrite(R.data(), 8, 9, stdout);
        fwrite(&quality, 1, 1, stdout);
        fwrite(&flags, 1, 1, stdout);
        fflush(stdout);
      });

  std::atomic<uint64_t> received(0), accepted(0);
  std::thread input([&]() {
    while (!done) {
      int c = fgetc(stdin);
      if (c == EOF) break;
      int64_t t;
      if (!readAll(&t, 8)) break;
      okvis::Time stamp(uint32_t(t / 1000000000LL), uint32_t(t % 1000000000LL));
      if (c == 'I') {
        double v[6];
        if (!readAll(v, sizeof(v))) break;
        const Eigen::Vector3d omega(v[0], v[1], v[2]), alpha(v[3], v[4], v[5]);
        estimator.addImuMeasurement(stamp, alpha, omega);
      } else if (c == 'F') {
        uint32_t n;
        if (!readAll(&n, 4)) break;
        std::map<size_t, cv::Mat> images;
        bool ok = true;
        for (uint32_t i = 0; i < n && ok; ++i) {
          uint32_t wh[2];
          ok = readAll(wh, 8);
          if (!ok) break;
          const int w = int(wh[0]), h = int(wh[1]);
          cv::Mat img(h, w, CV_8UC1);
          ok = readAll(img.data, size_t(wh[0]) * wh[1]);
          images[i] = img;
        }
        if (!ok) break;
        ++received;
        if (estimator.addImages(stamp, images)) ++accepted;
      } else {
        LOG(ERROR) << "bad record type " << c;
        break;
      }
    }
    done = true;
  });

  signal(SIGINT, [](int) { done = true; });
  signal(SIGTERM, [](int) { done = true; });
  auto lastStats = std::chrono::steady_clock::now();
  while (!done) {
    estimator.processFrame();
    const auto now = std::chrono::steady_clock::now();
    if (now - lastStats > std::chrono::milliseconds(500)) {
      lastStats = now;
      std::lock_guard<std::mutex> lock(outMutex);
      const uint64_t s[2] = {received.load(), accepted.load()};
      fputc('S', stdout);
      fwrite(s, 8, 2, stdout);
      fflush(stdout);
    }
    std::this_thread::sleep_for(std::chrono::milliseconds(1));
  }
  estimator.stopThreading();
  fclose(stdin);
  if (input.joinable()) input.detach();
  return EXIT_SUCCESS;
}
