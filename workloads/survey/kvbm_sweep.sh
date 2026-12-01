#!/usr/bin/env bash
# kvbm_sweep.sh — vLLM with Dynamo KVBM: the two-round prompt test (vllm_kv.py) with no offload, a host tier
# big enough for all the KV, and a small host tier in front of a disk tier. KVBM's default disk filter only
# writes a block to disk once it has been reused, so in a two-round test nothing reaches disk (and the small
# host tier thrashes: 0% hits); the _nofilter arm turns the filter off so round 2 loads from disk.
# ARMS overrides the arm list.
# vLLM runs its engine in-process (VLLM_ENABLE_V1_MULTIPROCESSING=0): with the engine in a separate process
# the KVBM 1.6.1 connector segfaults on this vLLM (0.32). Usage: bash kvbm_sweep.sh CKPT OUT.jsonl [CUFILE_JSON]
set -u
C=$1; OUT=$2; HERE=$(cd "$(dirname "$0")" && pwd); REPS=${REPS:-3}
[ -n "${3:-}" ] && export CUFILE_ENV_PATH_JSON=$3
export LD_LIBRARY_PATH=${LD_LIBRARY_PATH:-/usr/local/cuda-12.8/lib64} VLLM_ENABLE_V1_MULTIPROCESSING=0
D=${DISK_DIR:-/mnt/nvme1/gdsight-survey/kvbm-disk}; mkdir -p "$D"
: > "$OUT"
for r in $(seq 1 "$REPS"); do
  for arm in ${ARMS:-none host16 host4_disk32 host4_disk32_nofilter}; do
    sync; echo 3 | sudo tee /proc/sys/vm/drop_caches >/dev/null; rm -rf "$D"/*
    case $arm in
      none)         env "$HOME/vllm-venv/bin/python" "$HERE/vllm_kv.py" "$C" --connector none ;;
      host16)       env DYN_KVBM_CPU_CACHE_GB=16 "$HOME/vllm-venv/bin/python" "$HERE/vllm_kv.py" "$C" --connector kvbm ;;
      host4_disk32) env DYN_KVBM_CPU_CACHE_GB=4 DYN_KVBM_DISK_CACHE_GB=32 DYN_KVBM_DISK_CACHE_DIR="$D" \
                      "$HOME/vllm-venv/bin/python" "$HERE/vllm_kv.py" "$C" --connector kvbm ;;
      host4_disk32_nofilter) env DYN_KVBM_CPU_CACHE_GB=4 DYN_KVBM_DISK_CACHE_GB=32 DYN_KVBM_DISK_CACHE_DIR="$D"                       DYN_KVBM_DISABLE_DISK_OFFLOAD_FILTER=true                       "$HOME/vllm-venv/bin/python" "$HERE/vllm_kv.py" "$C" --connector kvbm ;;
    esac > "$OUT.$arm.r$r.log" 2>&1
    grep -h '"workload"' "$OUT.$arm.r$r.log" | python3 -c "import json,sys; d=json.loads(sys.stdin.read()); d.update(arm='$arm', rep=$r); print(json.dumps(d))" >> "$OUT" \
      || echo "{\"arm\": \"$arm\", \"rep\": $r, \"failed\": true}" >> "$OUT"
    echo "$(date +%T) $arm r$r $(tail -1 "$OUT")"
  done
done
echo DONE
