#!/usr/bin/env bash
# lmc_trace_k70.sh — E31: GDSight traces of the LMCache GDS L1 server in the F4 workload on kernel 7.0, for cuFile
# 1.13 with LMCache's flags (0x7), cuFile 1.20 with 0x7, and cuFile 1.20 with 0xF. The wheel-dmaiter tracer prefix
# probes libcufile through /var/lib/gdsight/libcufile-wheel.so, which is pointed at the cuFile under test and restored
# afterwards; LMCache's stream flags are switched in the installed file and restored to 0x7.
# Usage: bash lmc_trace_k70.sh OUTDIR
set -u
D=$1; mkdir -p "$D"; B=$HOME/repro/survey/bin
F=$HOME/vllm-venv/lib/python3.12/site-packages/lmcache/v1/gpu_connector/gds_backends/cufile.py
LINK=/var/lib/gdsight/libcufile-wheel.so; ORIG=$(readlink "$LINK")
L113=/usr/local/cuda-12.8/targets/x86_64-linux/lib; L120=/usr/local/cuda-13.5/targets/x86_64-linux/lib
setflags() { sed -i "s/^_STREAM_REGISTER_FLAGS = 0x[0-9A-Fa-f]*$/_STREAM_REGISTER_FLAGS = $1/" "$F"; grep -q "^_STREAM_REGISTER_FLAGS = $1$" "$F"; }
restore() { setflags 0x7; sudo ln -sfn "$ORIG" "$LINK"; }
trap restore EXIT
for v in cf113_0x7 cf120_0x7 cf120_0xF; do
  case $v in
    cf113_0x7) lib=$L113/libcufile.so.1.13.1; ld=$L113; cfg=""; fl=0x7 ;;
    cf120_0x7) lib=$L120/libcufile.so.1.20.0; ld=$L120; cfg=$HOME/driver-upgrade/cufile-1.20-p2pdma.json; fl=0x7 ;;
    cf120_0xF) lib=$L120/libcufile.so.1.20.0; ld=$L120; cfg=$HOME/driver-upgrade/cufile-1.20-p2pdma.json; fl=0xF ;;
  esac
  sudo ln -sfn "$lib" "$LINK"; setflags $fl
  sync; echo 3 | sudo tee /proc/sys/vm/drop_caches >/dev/null
  LMC_LD=$ld PREFIX=$HOME/dc-prefix-wheeldmaiter bash $B/lmc_trace.sh "$D/lmc_$v.pfw.gz" $cfg > "$D/lmc_$v.run.txt" 2>&1
  python3 $B/async_inside.py "$D/lmc_$v.pfw.gz" --json "$D/lmc_$v.inside.json" > /dev/null 2>&1
  echo "$(date +%T) $v $(cat "$D/lmc_$v.client.json" 2>/dev/null | cut -c1-200)" >> "$D/e31.log"
done
echo DONE >> "$D/e31.log"
