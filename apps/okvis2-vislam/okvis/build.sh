#!/bin/bash
# Cross-compile okvis_live for the OAK 4 (aarch64, Debian 12 like luxonis/oakapp-base) and collect it with
# its shared libraries in okvis/bundle/, which the app package includes.
# Needs Docker on an x86-64 Linux host, git, about 10 GB of disk; takes a few minutes on 8+ cores.
set -euo pipefail
cd "$(dirname "$0")"

COMMIT=a246c7addc87840ed5e95e82e2d737b94e810711  # OKVIS2-X commit the patches apply to
IMAGE=okvis2-vislam-cross

if [ ! -d OKVIS2-X/.git ]; then
  git clone https://github.com/ethz-mrl/OKVIS2-X
fi
if [ ! -f OKVIS2-X/.okvis_live_patched ]; then
  git -C OKVIS2-X checkout -q "$COMMIT"
  git -C OKVIS2-X -c url."https://github.com/".insteadOf="git@github.com:" submodule update --init --recursive
  git -C OKVIS2-X apply ../patches/okvis2x.patch                   # PCL without its CMake config, okvis_live target, keyframe image release
  git -C OKVIS2-X/external/brisk apply ../../../patches/brisk.patch  # NEON detection when cross-compiling
  touch OKVIS2-X/.okvis_live_patched
fi

docker build -t "$IMAGE" - < Dockerfile.cross

mkdir -p build-arm64
docker run --rm -u "$(id -u):$(id -g)" -v "$PWD":/w -w /w/build-arm64 "$IMAGE" bash -c '
set -e
F="-march=armv8.2-a -mtune=cortex-a710"
cmake -G Ninja ../OKVIS2-X -DCMAKE_TOOLCHAIN_FILE=/w/toolchain-aarch64.cmake -DCMAKE_BUILD_TYPE=Release \
  -DUSE_NN=OFF -DHAVE_LIBREALSENSE=OFF -DBUILD_ROS2=OFF -DUSE_COLIDMAP=OFF \
  -DPCL_INCLUDE_DIRS=/usr/include/pcl-1.13 "-DPCL_LIBRARIES=pcl_io;pcl_common" \
  -DCMAKE_CXX_FLAGS="$F" -DCMAKE_C_FLAGS="$F" -DCMAKE_EXE_LINKER_FLAGS="-Wl,--as-needed"
ninja okvis_live
'

# okvis_live, the loop-closure vocabulary, the OKVIS2-X licence and the shared-library closure (minus glibc)
rm -rf bundle && mkdir -p bundle/lib
docker run --rm -u "$(id -u):$(id -g)" -v "$PWD":/w -w /w "$IMAGE" bash -c '
set -e
cp build-arm64/okvis_live OKVIS2-X/resources/small_voc.yml.gz bundle/
cp OKVIS2-X/LICENSE bundle/LICENSE.OKVIS2-X
aarch64-linux-gnu-strip bundle/okvis_live
declare -A seen
queue=(bundle/okvis_live)
while [ ${#queue[@]} -gt 0 ]; do
  f=${queue[0]}; queue=("${queue[@]:1}")
  for n in $(aarch64-linux-gnu-readelf -d "$f" | sed -n "s/.*(NEEDED).*\[\(.*\)\]/\1/p"); do
    [ -n "${seen[$n]:-}" ] && continue; seen[$n]=1
    case $n in libc.so.6|libm.so.6|libpthread.so.0|libdl.so.2|librt.so.1|ld-linux-aarch64.so.1|libutil.so.1|libresolv.so.2) continue;; esac
    p=""
    for d in /usr/lib/aarch64-linux-gnu /lib/aarch64-linux-gnu /usr/lib/aarch64-linux-gnu/openblas-openmp /usr/aarch64-linux-gnu/lib; do
      [ -e "$d/$n" ] && { p="$d/$n"; break; }
    done
    [ -z "$p" ] && p=$(find /usr/lib /lib -name "$n" 2>/dev/null | head -1)
    if [ -z "$p" ]; then echo "MISSING $n (needed by $f)"; exit 1; fi
    cp -L "$p" bundle/lib/$n; queue+=("bundle/lib/$n")
  done
done
'
du -sh bundle
echo "okvis_live and $(ls bundle/lib | wc -l) libraries are in $(pwd)/bundle"

