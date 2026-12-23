#!/bin/bash
# Build okvis_live on the OAK 4 while oakctl builds the app (a build step in oakapp.toml), when no prebuilt
# okvis/bundle/okvis_live is present. Runs in the app's build container (Debian 12, arm64);
# prepare_build_container in oakapp.toml installs the compilers and -dev packages, and prepare_container the
# runtime libraries. The first build takes about 15 minutes on the device; later builds reuse the cached layer.
#
# okvis/build.sh cross-compiles the same binary on an x86-64 PC in a few minutes and bundles its libraries;
# with that bundle in place this script only checks it and exits.
set -euo pipefail
cd "$(dirname "$0")"

COMMIT=a246c7addc87840ed5e95e82e2d737b94e810711  # OKVIS2-X commit the patches apply to (same as build.sh)
JOBS=${OKVIS_BUILD_JOBS:-4}
SRC=/tmp/okvis-src  # okvis_live.cpp goes next to OKVIS2-X/: the patched CMakeLists.txt uses ../okvis_live.cpp

if [ -f bundle/okvis_live ]; then
  chmod +x bundle/okvis_live
  echo "Using the prebuilt okvis/bundle/okvis_live"
  exit 0
fi

echo "Building okvis_live on the device (OKVIS2-X ${COMMIT:0:7}, $JOBS jobs)"
rm -rf "$SRC" /tmp/okvis-build
mkdir -p "$SRC"
git clone --quiet https://github.com/ethz-mrl/OKVIS2-X "$SRC/OKVIS2-X"
git -C "$SRC/OKVIS2-X" checkout --quiet "$COMMIT"
git -C "$SRC/OKVIS2-X" -c url."https://github.com/".insteadOf="git@github.com:" \
  submodule update --init --recursive --depth 1 --quiet external/brisk external/DBoW2 external/opengv external/ceres-solver supereight2 \
  || git -C "$SRC/OKVIS2-X" -c url."https://github.com/".insteadOf="git@github.com:" submodule update --init --recursive --quiet
git -C "$SRC/OKVIS2-X" apply "$PWD/patches/okvis2x.patch"           # PCL without its CMake config, okvis_live target, keyframe image release
git -C "$SRC/OKVIS2-X/external/brisk" apply "$PWD/patches/brisk.patch"  # NEON detection
cp okvis_live.cpp "$SRC/okvis_live.cpp"

F="-march=armv8.2-a -mtune=cortex-a710"
# The build container has only the versioned OpenBLAS libraries, not the unversioned development links.
L=/usr/lib/$(gcc -dumpmachine)/openblas-openmp
if ! cmake -S "$SRC/OKVIS2-X" -B /tmp/okvis-build -G Ninja -DCMAKE_BUILD_TYPE=Release \
  -DUSE_NN=OFF -DHAVE_LIBREALSENSE=OFF -DBUILD_ROS2=OFF -DUSE_COLIDMAP=OFF \
  -DPCL_INCLUDE_DIRS=/usr/include/pcl-1.13 "-DPCL_LIBRARIES=pcl_io;pcl_common" \
  "-DBLAS_LIBRARIES=$L/libblas.so.3" "-DLAPACK_LIBRARIES=$L/liblapack.so.3" \
  -DCMAKE_CXX_FLAGS="$F" -DCMAKE_C_FLAGS="$F" -DCMAKE_EXE_LINKER_FLAGS="-Wl,--as-needed"; then
  tail -n 60 /tmp/okvis-build/CMakeFiles/CMakeError.log 2>/dev/null || true
  exit 1
fi
ninja -C /tmp/okvis-build -j "$JOBS" okvis_live

# okvis_live loads the DBoW2 vocabulary from its own directory. Its libraries come from the Debian packages
# in prepare_container, so bundle/lib stays empty.
mkdir -p bundle
cp /tmp/okvis-build/okvis_live "$SRC/OKVIS2-X/resources/small_voc.yml.gz" bundle/
cp "$SRC/OKVIS2-X/LICENSE" bundle/LICENSE.OKVIS2-X
strip bundle/okvis_live
rm -rf "$SRC" /tmp/okvis-build
ls -la bundle
