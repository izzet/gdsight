#!/usr/bin/env bash
# Validate gds-diag runtime-check on the kernel PCI P2PDMA route (CUDA 12.8, cuFile 1.13).
# Five workloads x two VFD forks for HDF5, each with and without --kernel-trace, three reps.
# On this route the nvidia-fs read counter stays 0, so only the kernel trace separates
# direct reads (pci_p2pdma_map_segment > 0) from host-staged ones.
# Usage: bash run_runtime_check_p2pdma.sh [OUT]
set -uo pipefail
GD=${GD:-$HOME/repro/magnum-io/gds-diag}
OUT=${1:-$HOME/repro/rc-p2pdma}; mkdir -p "$OUT"
CUDA=${CUDA:-/usr/local/cuda-12.8}
S=${S:-/mnt/nvme1/gdstrace-smoke}; G=$CUDA/gds/tools/gdsio
REPS=${REPS:-3}
echo 1 | sudo tee /sys/module/nvidia_fs/parameters/rw_stats_enabled >/dev/null

declare -a NAMES CMDS VFDS
add(){ NAMES+=("$1"); VFDS+=("$2"); CMDS+=("$3"); }
for fork in hpcio nvlegate; do
  add "hdf5_${fork}_cache_on"   "$HOME/vfd-gds-${fork}-cu128" "/tmp/hdf5_gds read $S/h5_chunk.h5 on"
  add "hdf5_${fork}_cache_off"  "$HOME/vfd-gds-${fork}-cu128" "/tmp/hdf5_gds read $S/h5_chunk.h5 off"
  add "hdf5_${fork}_contiguous" "$HOME/vfd-gds-${fork}-cu128" "/tmp/hdf5_gds read $S/h5_contig.h5 on"
done
add gdsio_gpu_direct "" "$G -f $S/ovh.dat -d 0 -w 1 -s 1G -i 1M -x 0 -I 0"
add gdsio_cpu_only   "" "$G -f $S/ovh.dat -d 0 -w 1 -s 1G -i 1M -x 1 -I 0"

cd "$GD"
for r in $(seq 1 "$REPS"); do
  for i in "${!NAMES[@]}"; do
    v=${VFDS[$i]}
    export HDF5_PLUGIN_PATH=${v:+$v/lib} LD_LIBRARY_PATH=$CUDA/lib64:$HOME/hdf5-gds/lib${v:+:$v/lib}
    for mode in plain ktrace; do
      sync; echo 3 | sudo tee /proc/sys/vm/drop_caches >/dev/null
      f=$OUT/${NAMES[$i]}_${mode}_r$r
      if [ $mode = plain ]; then
        python3 gds-diag.py runtime-check --json --path "$S" -- ${CMDS[$i]} > "$f.json" 2> "$f.err"
      else
        sudo -E python3 gds-diag.py runtime-check --json --kernel-trace --path "$S" -- ${CMDS[$i]} > "$f.json" 2> "$f.err"
      fi
      echo "$(date +%T) ${NAMES[$i]} $mode r$r exit=$?"
    done
  done
done
# One human-readable report per case, for the record.
for i in "${!NAMES[@]}"; do
  v=${VFDS[$i]}; export HDF5_PLUGIN_PATH=${v:+$v/lib} LD_LIBRARY_PATH=$CUDA/lib64:$HOME/hdf5-gds/lib${v:+:$v/lib}
  sync; echo 3 | sudo tee /proc/sys/vm/drop_caches >/dev/null
  sudo -E python3 gds-diag.py runtime-check --kernel-trace --path "$S" -- ${CMDS[$i]} > "$OUT/${NAMES[$i]}_ktrace.txt" 2>&1
done
echo DONE
