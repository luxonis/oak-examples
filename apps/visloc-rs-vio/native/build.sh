#!/usr/bin/env bash
# Build the visloc-rs estimator used by this example into native/bin/visloc_vio.
#
# - On an aarch64 Linux machine (including the OAK 4 app build container) it
#   builds natively.
# - On an x86_64 Linux machine with `--target aarch64` it cross-builds a static
#   aarch64 musl binary with Zig 0.14.1 as C compiler/linker, for copying into
#   the app before `oakctl app run`.
# - Without `--target`, it builds for the current machine (useful for running
#   main.py on a host in peripheral mode).
#
# The visloc-rs source is pinned by commit; the adapter visloc_vio.rs is added
# to its visloc-basalt examples before building.
set -euo pipefail

VISLOC_REPO="https://github.com/CenekAlbl/visloc-rs"
VISLOC_COMMIT="dfa304d0b355065a2156fe91ade9650d3af05936"
RUST_VERSION="1.94.0"
FEATURES="basalt-lm-workspace-reuse,basalt-timing-breakdown"

here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
target=""
if [[ "${1:-}" == "--target" ]]; then
    [[ "${2:-}" == "aarch64" ]] || { echo "Only '--target aarch64' is supported." >&2; exit 2; }
    target="aarch64-unknown-linux-musl"
fi

# ELF e_machine of an existing binary: 183 = aarch64, 62 = x86_64.
elf_machine() { od -An -t u2 -j 18 -N 2 "$1" | tr -d ' '; }
case "${target:-$(uname -m)}" in
    aarch64*) wanted=183 ;;
    x86_64) wanted=62 ;;
    *) wanted="" ;;
esac
# Check -f, not -x: the OAK 4 app package drops the executable bit (main.py restores it).
if [[ -f "$here/bin/visloc_vio" && -z "${VISLOC_REBUILD:-}" && "$(elf_machine "$here/bin/visloc_vio")" == "$wanted" ]]; then
    echo "Using existing $here/bin/visloc_vio (set VISLOC_REBUILD=1 to rebuild)."
    exit 0
fi

cargo="cargo"
command -v cargo >/dev/null || cargo="$HOME/.cargo/bin/cargo"
work="${VISLOC_BUILD_DIR:-$(mktemp -d)}"
source="$work/visloc-rs-$VISLOC_COMMIT"
if [[ ! -d "$source" ]]; then
    echo "Downloading visloc-rs $VISLOC_COMMIT ..."
    curl -fsSL "$VISLOC_REPO/archive/$VISLOC_COMMIT.tar.gz" | tar -xz -C "$work"
fi
cp "$here/visloc_vio.rs" "$source/pipelines/basalt/examples/visloc_vio.rs"

args=(+"$RUST_VERSION" build --locked --release -p visloc-basalt --example visloc_vio --features "$FEATURES")
if [[ -n "$target" ]]; then
    zig="${ZIG:-$(command -v zig || true)}"
    [[ -n "$zig" ]] || { echo "Cross-building needs Zig 0.14.1 on PATH or ZIG=/path/to/zig." >&2; exit 2; }
    rustup target add "$target" --toolchain "$RUST_VERSION"
    chmod +x "$source/oak4/ffc/zig-cc"
    export ZIG="$zig"
    export CC_aarch64_unknown_linux_musl="$source/oak4/ffc/zig-cc"
    export CARGO_TARGET_AARCH64_UNKNOWN_LINUX_MUSL_LINKER="$source/oak4/ffc/zig-cc"
    export RUSTFLAGS="-C link-self-contained=no"
    args+=(--target "$target")
    output="$source/target/$target/release/examples/visloc_vio"
else
    output="$source/target/release/examples/visloc_vio"
fi

(cd "$source" && CARGO_BUILD_JOBS="${CARGO_BUILD_JOBS:-4}" "$cargo" "${args[@]}")
mkdir -p "$here/bin"
cp "$output" "$here/bin/visloc_vio"
echo "Built $here/bin/visloc_vio from visloc-rs $VISLOC_COMMIT"
[[ -n "${VISLOC_BUILD_DIR:-}" ]] || rm -rf "$work"
