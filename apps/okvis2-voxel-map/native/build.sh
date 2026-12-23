#!/bin/bash
# Build the OKVIS2-X live runner (okvis_live) for the app. Runs in the oakapp build container on the
# device (Debian 12, arm64) as a build step; prepare_build_container in oakapp.toml installs the
# compilers and -dev packages.
#
# A prebuilt aarch64 native/bin/okvis_live (for example cross-compiled on a PC) skips the build.
set -euo pipefail
cd "$(dirname "$0")"

OKVIS_COMMIT=a246c7addc87840ed5e95e82e2d737b94e810711
JOBS=${OKVIS_BUILD_JOBS:-4}

mkdir -p bin
if [ ! -x bin/okvis_live ] && [ -f bin/okvis_live ]; then chmod +x bin/okvis_live; fi
if [ -x bin/okvis_live ]; then
  echo "Using prebuilt native/bin/okvis_live"
else
  rm -rf /tmp/okvis-src /tmp/okvis-build
  git clone --quiet https://github.com/ethz-mrl/OKVIS2-X /tmp/okvis-src
  git -C /tmp/okvis-src checkout --quiet "$OKVIS_COMMIT"
  git -C /tmp/okvis-src -c url."https://github.com/".insteadOf="git@github.com:" \
    submodule update --init --recursive --depth 1 --quiet external/brisk external/DBoW2 external/opengv external/ceres-solver supereight2 \
    || git -C /tmp/okvis-src -c url."https://github.com/".insteadOf="git@github.com:" submodule update --init --recursive --quiet
  cp okvis_live.cpp /tmp/okvis_live.cpp
  git -C /tmp/okvis-src apply "$PWD/okvis2x.patch"
  git -C /tmp/okvis-src/external/brisk apply "$PWD/brisk.patch"
  F="-march=armv8.2-a -mtune=cortex-a710"
  # In the app build container the unversioned libblas.so / liblapack.so development links of OpenBLAS are
  # not present, only the versioned libraries; link those directly (same sonames at run time).
  L=/usr/lib/$(gcc -dumpmachine)/openblas-openmp
  if ! cmake -S /tmp/okvis-src -B /tmp/okvis-build -G Ninja -DCMAKE_BUILD_TYPE=Release \
    -DUSE_NN=OFF -DHAVE_LIBREALSENSE=OFF -DBUILD_ROS2=OFF -DUSE_COLIDMAP=OFF \
    -DPCL_INCLUDE_DIRS=/usr/include/pcl-1.13 "-DPCL_LIBRARIES=pcl_io;pcl_common" \
    "-DBLAS_LIBRARIES=$L/libblas.so.3" "-DLAPACK_LIBRARIES=$L/liblapack.so.3" \
    -DCMAKE_CXX_FLAGS="$F" -DCMAKE_C_FLAGS="$F" -DCMAKE_EXE_LINKER_FLAGS="-Wl,--as-needed"; then
    tail -n 60 /tmp/okvis-build/CMakeFiles/CMakeError.log 2>/dev/null || true
    exit 1
  fi
  ninja -C /tmp/okvis-build -j "$JOBS" okvis_live
  cp /tmp/okvis-build/okvis_live bin/okvis_live
  strip bin/okvis_live
fi

# Runtime data next to the binary: the DBoW2 vocabulary okvis_live loads from its own directory,
# and the OKVIS2 parameter template the app fills in from the device calibration.
if [ ! -f bin/small_voc.yml.gz ] || [ ! -f bin/okvis2_template.yaml ]; then
  if [ ! -d /tmp/okvis-src ]; then
    git clone --quiet https://github.com/ethz-mrl/OKVIS2-X /tmp/okvis-src
    git -C /tmp/okvis-src checkout --quiet "$OKVIS_COMMIT"
  fi
  cp /tmp/okvis-src/resources/small_voc.yml.gz bin/
  cp /tmp/okvis-src/config/hilti22/okvis2.yaml bin/okvis2_template.yaml
fi
rm -rf /tmp/okvis-src /tmp/okvis-build /tmp/okvis_live.cpp
ls -la bin
