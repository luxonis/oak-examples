// okvis_live: OKVIS2-X visual-inertial SLAM fed over stdin by main.py (see utils/okvis_process.py).
//
// stdin records (little endian):
//   'F' int64 t_ns, uint32 n, n x { uint32 w, uint32 h, w*h bytes gray8 }    synchronised frame set
//   'I' int64 t_ns, 3 x double gyro [rad/s], 3 x double accel [m/s^2]        IMU sample
// stdout records:
//   'S' uint64 frames_received, uint64 frames_accepted     counters; the first one means "ready for input"
//   'P' uint64 id, int64 t_ns, 3 x double p_WS, 9 x double R_WS (row major),
//       uint8 tracking quality (0 good, 1 marginal, 2 lost)                   newest estimate
//   'U' uint32 n, n x { uint64 id, 3 x double p_WS }                         re-optimised past states
//   'L' uint32 n, n x { uint64 id, 3 x float xyz_W, float quality }          updated landmarks
#include <atomic>
#include <chrono>
#include <cmath>
#include <cstdio>
#include <fstream>
#include <map>
#include <mutex>
#include <thread>
#include <vector>

#include <boost/filesystem.hpp>
#include <glog/logging.h>
#include <opencv2/core.hpp>

#include <okvis/ThreadedSlam.hpp>
#include <okvis/ViParametersReader.hpp>

namespace {

std::mutex outMutex;

bool readAll(void* dst, size_t n) { return fread(dst, 1, n, stdin) == n; }

void writeStats(uint64_t received, uint64_t accepted) {
  const uint64_t s[2] = {received, accepted};
  fputc('S', stdout);
  fwrite(s, 8, 2, stdout);
  fflush(stdout);
}

}  // namespace

int main(int argc, char** argv) {
  google::InitGoogleLogging(argv[0]);
  FLAGS_stderrthreshold = 1;  // warnings and errors to stderr
  if (argc != 2) {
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
  estimator.setBlocking(false);  // drop frames rather than fall behind
  estimator.setOptimisedGraphCallback(
      [](const okvis::State& state, const okvis::TrackingState& trackingState,
         std::shared_ptr<const okvis::AlignedMap<okvis::StateId, okvis::State>> updatedStates,
         std::shared_ptr<const okvis::MapPointVector> landmarks) {
        std::lock_guard<std::mutex> lock(outMutex);
        const uint64_t id = state.id.value();
        const int64_t t = int64_t(state.timestamp.toNSec());
        const Eigen::Vector3d p = state.T_WS.r();
        const Eigen::Matrix<double, 3, 3, Eigen::RowMajor> R = state.T_WS.C();
        const uint8_t quality = uint8_t(trackingState.trackingQuality);
        fputc('P', stdout);
        fwrite(&id, 8, 1, stdout);
        fwrite(&t, 8, 1, stdout);
        fwrite(p.data(), 8, 3, stdout);
        fwrite(R.data(), 8, 9, stdout);
        fwrite(&quality, 1, 1, stdout);
        if (updatedStates && !updatedStates->empty()) {
          const uint32_t n = uint32_t(updatedStates->size());
          fputc('U', stdout);
          fwrite(&n, 4, 1, stdout);
          for (const auto& s : *updatedStates) {
            const uint64_t sid = s.first.value();
            const Eigen::Vector3d sp = s.second.T_WS.r();
            fwrite(&sid, 8, 1, stdout);
            fwrite(sp.data(), 8, 3, stdout);
          }
        }
        if (landmarks && !landmarks->empty()) {
          std::vector<char> buf;
          uint32_t n = 0;
          for (const auto& lm : *landmarks) {
            if (std::abs(lm.point[3]) < 1e-9) continue;  // point at infinity
            const uint64_t lid = lm.id;
            const float v[4] = {float(lm.point[0] / lm.point[3]), float(lm.point[1] / lm.point[3]),
                                float(lm.point[2] / lm.point[3]), float(lm.quality)};
            buf.insert(buf.end(), (const char*)&lid, (const char*)&lid + 8);
            buf.insert(buf.end(), (const char*)v, (const char*)v + 16);
            ++n;
          }
          fputc('L', stdout);
          fwrite(&n, 4, 1, stdout);
          fwrite(buf.data(), 1, buf.size(), stdout);
        }
        fflush(stdout);
      });

  std::atomic_bool done(false);
  std::atomic<uint64_t> received(0), accepted(0);
  {
    std::lock_guard<std::mutex> lock(outMutex);
    writeStats(0, 0);  // ready: the vocabulary is loaded
  }

  std::thread input([&]() {
    while (!done) {
      const int c = fgetc(stdin);
      if (c == EOF) break;
      int64_t t;
      if (!readAll(&t, 8)) break;
      const okvis::Time stamp(uint32_t(t / 1000000000LL), uint32_t(t % 1000000000LL));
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
          cv::Mat img(static_cast<int>(wh[1]), static_cast<int>(wh[0]), CV_8UC1);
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

  auto lastStats = std::chrono::steady_clock::now();
  while (!done) {
    estimator.processFrame();
    const auto now = std::chrono::steady_clock::now();
    if (now - lastStats > std::chrono::milliseconds(500)) {
      lastStats = now;
      std::lock_guard<std::mutex> lock(outMutex);
      writeStats(received.load(), accepted.load());
    }
    std::this_thread::sleep_for(std::chrono::milliseconds(1));
  }
  estimator.stopThreading();
  fclose(stdin);
  if (input.joinable()) input.detach();
  return EXIT_SUCCESS;
}

