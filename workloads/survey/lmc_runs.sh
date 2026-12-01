#!/usr/bin/env bash
# lmc_runs.sh — untraced repetitions of the F4 experiment: vLLM (vllm_kv.py) against an LMCache MP server with a
# GDS L1 tier, with LMCache's stream-register flags as shipped (0x7) and with 0xF, plus DRAM-L1 and no-LMCache arms.
# The flags are switched by editing the installed LMCache file (lmcache/v1/gpu_connector/gds_backends/cufile.py) and
# restored to 0x7 at the end. Same server settings as lmc_trace.sh (chunk 256, L1 16 GiB, LRU).
# Usage: bash lmc_runs.sh CKPT OUT.jsonl  (env: REPS=3 ARMS="none dram gds_0x7 gds_0xF" PROMPTS=16 GPU_MEM=0.70)
set -u
C=$1; OUT=$2; HERE=$(cd "$(dirname "$0")" && pwd)
V=$HOME/vllm-venv/bin; G=${GDS_DIR:-/mnt/nvme1/gdsight-survey/lmcache-gds}
F=$HOME/vllm-venv/lib/python3.12/site-packages/lmcache/v1/gpu_connector/gds_backends/cufile.py
export LD_LIBRARY_PATH=${LMC_LD:-/usr/local/cuda-12.8/lib64}   # E19: LMC_LD picks the libcufile the server's bindings load
TAG=${TAG:-}
DRV=$(grep -oE '[0-9]+\.[0-9]+\.[0-9]+' /proc/driver/nvidia/version | head -1)
setflags() { sed -i "s/^_STREAM_REGISTER_FLAGS = 0x[0-9A-Fa-f]*$/_STREAM_REGISTER_FLAGS = $1/" "$F"; grep -q "^_STREAM_REGISTER_FLAGS = $1$" "$F"; }
trap 'setflags 0x7' EXIT
CLIENT_ARGS="--prompts ${PROMPTS:-16} --gpu-mem ${GPU_MEM:-0.70}"
for r in $(seq 1 "${REPS:-3}"); do
  for arm in ${ARMS:-none dram gds_0x7 gds_0xF}; do
    sync; echo 3 | sudo tee /proc/sys/vm/drop_caches >/dev/null
    LOG=$OUT.$arm$TAG.r$r
    if [ "$arm" = none ]; then
      "$V/python" "$HERE/vllm_kv.py" "$C" --connector none $CLIENT_ARGS > "$LOG.client.log" 2>&1
    else
      case $arm in
        dram)    SRV=(--l1-size-gb 16) ;;
        gds_0x7) setflags 0x7; SRV=(--l1-size-gb 16 --gds-l1-path "$G") ;;
        gds_0xF) setflags 0xF; SRV=(--l1-size-gb 16 --gds-l1-path "$G") ;;
      esac
      rm -rf "$G"; mkdir -p "$G"
      "$V/lmcache" server --port 5555 --chunk-size 256 --eviction-policy LRU "${SRV[@]}" > "$LOG.server.log" 2>&1 &
      S=$!
      for i in $(seq 1 180); do grep -q "Starting LMCache HTTP server" "$LOG.server.log" 2>/dev/null && break; sleep 1; done; sleep 4
      "$V/python" "$HERE/vllm_kv.py" "$C" --connector lmcache $CLIENT_ARGS > "$LOG.client.log" 2>&1
      sleep 2; kill -INT "$S" 2>/dev/null; wait "$S" 2>/dev/null
    fi
    grep -h '"workload"' "$LOG.client.log" | tail -1 | python3 -c "import json,sys; d=json.loads(sys.stdin.read()); d.update(arm='$arm$TAG', rep=$r, driver='$DRV', ckpt='$(basename "$C")'); print(json.dumps(d))" >> "$OUT" \
      || echo "{\"arm\": \"$arm\", \"rep\": $r, \"failed\": true}" >> "$OUT"
    echo "$(date +%T) $arm r$r $(tail -1 "$OUT")"
  done
done
echo DONE
