#!/usr/bin/env bash
# h2h_runs.sh — E32: the same run of each survey case under each tool a user could reach for, so a matrix of which
# tool answers which question can be filled from real output instead of claims.
#
# Cases (all on cuFile 1.20 so Nsight Systems' --gds-metrics, which needs GDS 1.16+, can work):
#   c3  KvikIO 26.10 small reads below its 16 KiB GDS threshold (workloads/rag_mixed.py, 8 threads); the KvikIO wheel's
#       libcufile (1.13) is pointed at cuFile 1.20 for the block and restored afterwards
#   f5  HDF5 2.3.0 + hpc-io vfd-gds 1.0.3, one H5Dread of the 256 MiB 256x256-chunked file into GPU memory
#   f4  cuFile stream API microbenchmark as LMCache uses it (stream_async_bench.py, flags 0x7)
# Tools, one cold-cache run each:
#   base     untraced, with iostat -x 1 alongside and /proc/diskstats + nvidia-fs stats before/after
#   stats    cuFile statistics (profile.cufile_stats=3) read with gds_stats -p PID -l 3 every 0.5 s while it runs
#   strace   strace -f -tt -T on the I/O and ioctl syscalls
#   nsys     Nsight Systems 2026.5.2 as root: --trace=cuda,nvtx,osrt,gds, --gds-metrics, --syscall=process-tree,
#            --storage-metrics on nvme1n1 (cuFile config with profile.nvtx on; cuFile 1.20 ignores that key and always
#            emits its NVTX ranges). Variants, given as tool names: nsys_nogdsm, nsys_gdsonly, nsys_deep, nsys_max (see
#            the nsys* case below). nsys_max needs tracing_on=0 for --ftrace (nsys reads 1 as "ftrace in use").
#   rc       gds-diag runtime-check --kernel-trace (izzet fork, branch fix/runtime-check-p2pdma-kernel7)
#   gdsight  GDSight tracer for kernel 7.0 with the CUDA runtime copy probes (~/dc-prefix-wheelcudartdmaiter)
# Usage: bash h2h_runs.sh OUTDIR [CASES] [TOOLS]
set -u
D=$1; CASES=${2:-"c3 f5 f4"}; TOOLS=${3:-"base stats strace nsys rc gdsight"}; mkdir -p "$D"; D=$(cd "$D" && pwd)
B=$HOME/repro/survey/bin; GD=$HOME/repro/magnum-io/gds-diag
L120=/usr/local/cuda-13.5/targets/x86_64-linux/lib; CFG=$HOME/driver-upgrade/cufile-1.20-p2pdma.json
NSYS=/opt/nvidia/nsight-systems/2026.5.2/bin/nsys; GDSSTATS=/usr/local/cuda-13.5/gds/tools/gds_stats
PREFIX=$HOME/dc-prefix-wheelcudartdmaiter
W=$HOME/survey-venv/lib/python3.12/site-packages/nvidia/cufile/lib
LINK=/var/lib/gdsight/libcufile-wheel.so; ORIG=$(readlink "$LINK")

# cuFile config variants: as is, with statistics level 3, with cuFile's NVTX ranges on (for Nsight Systems)
mkcfg() { python3 - "$CFG" "$2" "$3" > "$1" <<'PY'
import json, re, sys
t = re.sub(r"(?m)^\s*//.*$", "", open(sys.argv[1]).read())
d = json.loads(t); d.setdefault("profile", {})[sys.argv[2]] = json.loads(sys.argv[3])
print(json.dumps(d, indent=1))
PY
}
mkcfg "$D/cufile-stats3.json" cufile_stats 3
mkcfg "$D/cufile-nvtx.json" nvtx true
mkdir -p "$D/roothome"   # HOME for the runs as root (CuPy writes its kernel cache there)

wheel_on() { [ -L "$W/libcufile.so.0" ] && return; mv "$W/libcufile.so.0" "$W/libcufile.so.0.orig113" && ln -s "$L120/libcufile.so.1.20.0" "$W/libcufile.so.0"; }
wheel_off() { [ -L "$W/libcufile.so.0" ] && rm "$W/libcufile.so.0" && mv "$W/libcufile.so.0.orig113" "$W/libcufile.so.0"; true; }
restore() { wheel_off; sudo ln -sfn "$ORIG" "$LINK"; }
trap restore EXIT
sudo ln -sfn "$L120/libcufile.so.1.20.0" "$LINK"   # GDSight's cuFile probes follow the library under test

cmd_for() { case $1 in
  c3) echo "$HOME/survey-venv/bin/python $B/rag_mixed.py --threads 8" ;;
  f5) echo "$B/h5_gpu_read_h523 /mnt/nvme1/gdsight-survey/h5small/chunk256k.h5 default gds" ;;
  f4) echo "$HOME/vllm-venv/bin/python $B/stream_async_bench.py --flags 0x7 --chunks 64" ;;
esac; }
# environment every run of a case gets (the cuFile config is passed separately)
envs_for() { case $1 in
  c3) echo "" ;;                                   # wheel swap makes KvikIO load cuFile 1.20
  f5|f4) echo "LD_LIBRARY_PATH=$L120" ;;
esac; }

cold() { sync; echo 3 | sudo tee /proc/sys/vm/drop_caches >/dev/null; sleep 1; }
snap() { { echo "## diskstats"; grep -w nvme1n1 /proc/diskstats; echo "## nvidia-fs"; cat /proc/driver/nvidia-fs/stats 2>/dev/null; } > "$1"; }
stamp() { echo "$(date +%T) $*" >> "$D/h2h.log"; }

for c in $CASES; do
  CMD=$(cmd_for "$c"); ENV=$(envs_for "$c")
  [ "$c" = c3 ] && wheel_on
  for t in $TOOLS; do
    o=$D/${c}_$t; cold; s=$(date +%s.%N); rc=0
    case $t in
      base)
        snap "$o.pre"; iostat -x -d -y nvme1n1 1 > "$o.iostat" 2>&1 & ip=$!
        env $ENV CUFILE_ENV_PATH_JSON=$CFG $CMD > "$o.out" 2>&1 || rc=$?
        kill $ip; snap "$o.post" ;;
      stats)
        env $ENV CUFILE_ENV_PATH_JSON=$D/cufile-stats3.json $CMD > "$o.out" 2>&1 & ap=$!
        : > "$o.gds_stats"
        # env execs the workload, so $ap is the workload's pid. gds_stats 1.20 (tool version 10) refreshes every -d ms
        # until killed and, once the target has exited, prints blank lines without end (it wrote 75 GB in 5 minutes
        # here), so each attach is bounded in time and size; squeeze blanks and keep every refresh.
        while kill -0 $ap 2>/dev/null; do
          echo "## $(date +%T.%N)" >> "$o.gds_stats"
          timeout -s INT 2 "$GDSSTATS" -p $ap -l 3 -d 250 2>&1 < /dev/null | tr -s ' \n' | head -c 4000000 >> "$o.gds_stats"
        done
        wait $ap || rc=$? ;;
      strace)
        env $ENV CUFILE_ENV_PATH_JSON=$CFG strace -f -tt -T -e trace=pread64,pwrite64,read,write,preadv,pwritev,preadv2,pwritev2,ioctl,openat,io_uring_enter,io_submit \
          -o "$o.strace" $CMD > "$o.out" 2>&1 || rc=$? ;;
      nsys*)
        # nsys: every storage-related option. Ablations: nsys_nogdsm (without --gds-metrics), nsys_gdsonly (only the GDS
        # trace, cuFile's own NVTX ranges off), nsys_deep (nsys plus CUDA, OS-runtime and Python backtraces / sampling).
        cfg=$D/cufile-nvtx.json
        opts=(--trace=cuda,nvtx,osrt,gds --gds-metrics=true --gds-libs-path="$L120" --syscall=process-tree
              --storage-metrics --storage-devices=nvme1n1)
        case $t in
          nsys_nogdsm) opts=(--trace=cuda,nvtx,osrt,gds --syscall=process-tree --storage-metrics --storage-devices=nvme1n1) ;;
          nsys_gdsonly) opts=(--trace=gds --sample=none --cpuctxsw=none); cfg=$CFG ;;
          nsys_deep) opts+=(--cudabacktrace=all --osrt-backtrace-threshold=0 --backtrace=dwarf)
                     [ "$c" != f5 ] && opts+=(--python-sampling=true --python-backtrace=cuda) ;;
          # nsys_max: everything in nsys and nsys_deep, plus OS-runtime file access records (off by default), kernel
          # NVMe/block tracepoints through ftrace, GPU metrics (ga100 set: PCIe throughput), all CUDA APIs and memory
          # usage; the workload runs as the calling user (--run-as) while nsys has root for ftrace and eBPF.
          nsys_max) opts+=(--osrt-file-access=true
                           --ftrace=nvme/nvme_setup_cmd,nvme/nvme_complete_rq,block/block_rq_issue,block/block_rq_complete
                           --gpu-metrics-devices=all --gpu-metrics-set=ga100 --cuda-trace-all-apis=true
                           --cuda-memory-usage=true --cudabacktrace=all --osrt-backtrace-threshold=0 --backtrace=dwarf
                           --run-as="$(id -un)")
                    [ "$c" != f5 ] && opts+=(--python-sampling=true --python-backtrace=cuda) ;;
        esac
        sudo env HOME=$D/roothome $ENV CUFILE_ENV_PATH_JSON=$cfg "$NSYS" profile --force-overwrite=true -o "$o" \
          "${opts[@]}" $CMD > "$o.out" 2>&1 || rc=$?
        sudo chown -R "$(id -un):$(id -gn)" "$D" ;;
      rc)
        (cd "$GD" && sudo env HOME=$D/roothome $ENV CUFILE_ENV_PATH_JSON=$CFG python3 gds-diag.py runtime-check --json --kernel-trace \
          --path /mnt/nvme1 -- $CMD > "$o.json" 2> "$o.err") || rc=$? ;;
      gdsight)
        env $ENV CUFILE_ENV_PATH_JSON=$CFG PREFIX=$PREFIX bash "$B/trace_cmd.sh" -p "$PREFIX" -o "$o.pfw.gz" -- $CMD > "$o.out" 2>&1 || rc=$? ;;
    esac
    e=$(date +%s.%N); stamp "$c $t rc=$rc wall=$(python3 -c "print(round($e-$s,2))")"
  done
  [ "$c" = c3 ] && wheel_off
done
stamp DONE
