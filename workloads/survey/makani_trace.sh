#!/usr/bin/env bash
# makani_trace.sh — trace makani_rollout.py (Makani's RolloutBuffer, HDF5 output) under GDSight.
# The hpc-io vfd-gds links the toolkit libcufile, but in a PyTorch process cuFile resolves to PyTorch's wheel copy
# (FINDINGS O4), so the wheel tracer is used; /var/lib/gdsight/libcufile-wheel.so must point at makani-venv's copy.
# Usage: bash makani_trace.sh OUT.pfw.gz [makani_rollout.py args...]
set -u
OUT=$1; shift; HERE=$(cd "$(dirname "$0")" && pwd)
export LD_LIBRARY_PATH=$HOME/hdf5-gds/lib:/usr/local/cuda-12.8/lib64 HDF5_PLUGIN_PATH=${HDF5_PLUGIN_PATH:-$HOME/vfd-gds-hpcio-cu128/lib}
TIMEOUT=${TIMEOUT:-600} bash "$HERE/trace_cmd.sh" -p "${PREFIX:-$HOME/dc-prefix-wheel}" -o "$OUT" -- \
  "$HOME/makani-venv/bin/python" "$HERE/makani_rollout.py" "$@"
