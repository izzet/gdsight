#!/usr/bin/env bash
# node_check.sh: on a GPU node, build the plugin tracer, run gds_probe_check under it with
# gdsight-trace and check the trace with check_trace.py. Needs passwordless sudo, CUDA with GDS
# (libcufile), and the build packages listed below.
#
#   DATA=/mnt/nvme1 tracer/test/node_check.sh                         # nvidia-fs host config
#   CONFIG=gdsight-p2pdma DATA=/mnt/nvme1 tracer/test/node_check.sh   # P2PDMA host config
#   SKIP_BUILD=1 DATA=/mnt/nvme1 tracer/test/node_check.sh            # reuse the last build
#
# DATA is a directory on the GDS mount (ext4 data=ordered on local NVMe); without NVMe, any ext4
# directory works and GDS falls back to POSIX I/O. Results go to $OUT.
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd)
repo=$(cd "$here/../.." && pwd)
PREFIX=${PREFIX:-$HOME/gdsight-tracer}
BUILD=${BUILD:-$HOME/gdsight-tracer-build}
CONFIG=${CONFIG:-gdsight-nvfs}
DATA=${DATA:?set DATA to a directory on the GDS mount, e.g. /mnt/nvme1}
CUDA_HOME=${CUDA_HOME:-/usr/local/cuda}
OUT=${OUT:-$HOME/gdsight-check/$(date +%Y%m%d-%H%M%S)-$CONFIG}
export CUDA_HOME
# Sign afresh into the results, so they keep the signed probe file and the signing log.
export GDSIGHT_CACHE_DIR=${GDSIGHT_CACHE_DIR:-$OUT/signed}
mkdir -p "$OUT" "$DATA"
log() { printf '\n=== %s\n' "$*"; }

log "environment -> $OUT/env.txt"
{
  echo "kernel: $(uname -r)"
  echo "cmdline iommu: $(grep -oE '[a-z_]*iommu=[a-z]*' /proc/cmdline | tr '\n' ' ')"
  nvidia-smi --query-gpu=name,driver_version --format=csv,noheader 2>/dev/null | sed 's/^/gpu: /' || echo "gpu: none"
  echo "modules: $(lsmod | awk '$1 ~ /^(nvidia_fs|nvme|nvme_core|nvidia)$/ {print $1}' | tr '\n' ' ')"
  echo "cuda: $(readlink -f "$CUDA_HOME")"
  echo "data mount: $(findmnt -no SOURCE,FSTYPE,OPTIONS -T "$DATA")"
  echo "checkout: $(git -C "$repo" rev-parse --short HEAD 2>/dev/null) $(git -C "$repo" status --short tracer | wc -l) changed files under tracer/"
} | tee "$OUT/env.txt"
missing=$(for p in build-essential cmake ninja-build git pkg-config clang llvm-dev libclang-dev \
  libelf-dev libssl-dev libcap-dev libyaml-cpp-dev libjson-c-dev zlib1g-dev libsqlite3-dev jq \
  "linux-headers-$(uname -r)"; do dpkg -s "$p" >/dev/null 2>&1 || echo "$p"; done | tr '\n' ' ')
[ -z "$missing" ] || { echo "missing packages: $missing"; echo "install them, then rerun"; exit 1; }

if [ -z "${SKIP_BUILD:-}" ]; then
  log "build $BUILD -> $PREFIX (log: $OUT/build.log)"
  cmake -S "$repo/tracer" -B "$BUILD" -G Ninja -DCMAKE_INSTALL_PREFIX="$PREFIX" ${CMAKE_ARGS:-} \
    >"$OUT/build.log" 2>&1 && cmake --build "$BUILD" >>"$OUT/build.log" 2>&1 \
    || { tail -40 "$OUT/build.log"; exit 1; }
  grep -E 'Plugins:|\(type [0-9]+\)' "$OUT/build.log" | sed 's/^-- //' || true
fi

log "test program"
gcc -O2 -o "$OUT/gds_probe_check" "$here/gds_probe_check.c" -I"$CUDA_HOME/include" \
  -L"$CUDA_HOME/lib64" -L"$CUDA_HOME/lib64/stubs" -lcufile -lcudart -lcuda -pthread
LD_LIBRARY_PATH="$CUDA_HOME/lib64" ldd "$OUT/gds_probe_check" | grep -E 'cufile|cudart|libcuda' | tee "$OUT/ldd.txt"

log "trace gds_probe_check: $CONFIG + cuda-copies + corrtest -> $OUT/trace.pfw.gz"
"$PREFIX/bin/gdsight-trace" -c "$CONFIG" -p cuda-copies -p "$here/corrtest.yaml" -o "$OUT/trace.pfw.gz" -- \
  env LD_LIBRARY_PATH="$CUDA_HOME/lib64" "$OUT/gds_probe_check" "$DATA/gdsight-check.bin" "$OUT/manifest.jsonl" \
  2>&1 | tee "$OUT/program.log"

log "check -> $OUT/check.txt"
python3 "$here/check_trace.py" manifest "$OUT/trace.pfw.gz" "$OUT/manifest.jsonl" | tee "$OUT/check.txt"
