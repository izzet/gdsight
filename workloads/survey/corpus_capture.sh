#!/usr/bin/env bash
# corpus_capture.sh — E37: a fixed trace corpus for nanalyzer, captured before the liqid07 lease ends.
#
# Every case runs three times, each from a cold page cache:
#   base     untraced (wall time), with LD_DEBUG=libs to record which libcufile / libcudart the run loads
#   nsys     stock Nsight Systems 2026.5.2, one fixed storage-oriented option set, no backtraces (see NSYS_OPTS);
#            the cuFile config gets profile.nvtx=true (cuFile 1.13 honors it, 1.20 always emits its ranges);
#            exported to SQLite next to the report
#   gdsight  GDSight tracer (~/dc-prefix-wheelcudartdmaiter) with its cuFile/cudart probe links pointed at the
#            libraries the base run loaded, restored afterwards
#   both     the nsys run executed inside the GDSight tracer: one run seen by both tools (NVTX regions + kernel route)
# ARMS="nsys gdsight both" selects the traced arms (base always runs).
# Cases: the five E36 screening workloads as shipped plus their measured fixes and contrasts; an NVTX-annotated
# training-like pipeline (nvtx_pipeline.py: serial, prefetch, I/O hidden by compute, 8 KvikIO threads, 4 KiB reads);
# vLLM engine loads
# (F2: fastsafetensors with and without registration, safetensors), LMCache GDS L1 with stream flags 0x7 and 0xF
# (F4, the only cases with GPU compute next to GDS I/O), and one large F5 read for scale tests.
# Usage: bash corpus_capture.sh OUTDIR [CASE...]   (default: all cases, in the order below)
set -u
D=$1; shift; mkdir -p "$D"; D=$(cd "$D" && pwd)
B=$HOME/repro/survey/bin; S=$HOME/screen
NSYS=/opt/nvidia/nsight-systems/2026.5.2/bin/nsys; PREFIX=$HOME/dc-prefix-wheelcudartdmaiter
L113=/usr/local/cuda-12.8/targets/x86_64-linux/lib; L120=/usr/local/cuda-13.5/targets/x86_64-linux/lib
LCF=/var/lib/gdsight/libcufile-wheel.so; LCR=/var/lib/gdsight/libcudart.so
ORIG_CF=$(readlink "$LCF"); ORIG_CR=$(readlink "$LCR")
LMCF=$HOME/vllm-venv/lib/python3.12/site-packages/lmcache/v1/gpu_connector/gds_backends/cufile.py
TR=/sys/kernel/debug/tracing/tracing_on
TMO=${TMO:-1800}
NSYS_OPTS=(--trace=cuda,nvtx,osrt --sample=process-tree --cpuctxsw=process-tree --syscall=process-tree
           --osrt-file-access=true --cuda-memory-usage=true
           --ftrace=block/block_rq_issue,block/block_rq_complete,nvme/nvme_setup_cmd,nvme/nvme_complete_rq,dma/dma_map_phys
           ${NSYS_EXTRA:-})   # NSYS_EXTRA: more options, e.g. --trace-fork-before-exec=true for forked workers (vLLM)

setflags() { sed -i "s/^_STREAM_REGISTER_FLAGS = 0x[0-9A-Fa-f]*$/_STREAM_REGISTER_FLAGS = $1/" "$LMCF"; }
restore() {
  sudo ln -sfn "$ORIG_CF" "$LCF"; sudo ln -sfn "$ORIG_CR" "$LCR"; setflags 0x7
  echo 1 | sudo tee $TR > /dev/null; sudo chown -R "$(id -un):$(id -gn)" "$D"
}
trap restore EXIT
cold() { [ -n "${PRE:-}" ] && bash -c "$PRE"; sync; echo 3 | sudo tee /proc/sys/vm/drop_caches > /dev/null; sleep 1; }   # PRE: per-case reset
ARMS=${ARMS:-"nsys gdsight both"}   # the base run always happens
want() { case " $ARMS " in *" $1 "*) return 0 ;; esac; return 1; }
appstatus() { grep -o 'Finished App (exit status [0-9]*)' "$1" 2>/dev/null | tail -1 | tr -d '()' | sed 's/Finished App //; s/ /_/g'; }
log() { echo "$(date -u +%FT%TZ) $*" | tee -a "$D/corpus.log"; }
nvtxcfg() {  # $1 base cuFile config -> $2 the same with profile.nvtx = true
  python3 - "$1" > "$2" <<'PY'
import json, re, sys
d = json.loads(re.sub(r"(?m)^\s*//.*$", "", open(sys.argv[1]).read()))
d.setdefault("profile", {})["nvtx"] = True
print(json.dumps(d, indent=1))
PY
}
# The command of each case, run as `bash -c` from the case's directory. CFG is the cuFile config.
case_def() {
  CFG=/etc/cufile.json; DIR=$HOME; KIND=plain; CFLIB=""; PRE=""   # CFLIB: cuFile the probes must follow when detection is ambiguous
  case $1 in
    w1_base)      DIR=$S/w1; CMD="$S/w1/reader /mnt/nvme1/gdsight-survey/h5small/chunk256k.h5 default gds" ;;
    w1_rowchunk)  DIR=$S/w1; CMD="$S/w1/reader /mnt/nvme1/gdsight-survey/h5small/rowchunk.h5 default gds" ;;
    w1_cacheoff)  DIR=$S/w1; CMD="$S/w1/reader /mnt/nvme1/gdsight-survey/h5small/chunk256k.h5 0 gds" ;;
    w1_sec2)      DIR=$S/w1; CMD="$S/w1/reader /mnt/nvme1/gdsight-survey/h5small/chunk256k.h5 default sec2" ;;
    w2_base)      DIR=$S/w2; CMD="$HOME/survey-venv/bin/python $S/w2/loader.py --threads 8" ;;
    w2_fix)       DIR=$S/w2; CMD="env KVIKIO_NTHREADS=8 $HOME/survey-venv/bin/python $S/w2/loader.py --threads 8 --coalesce 1048576" ;;
    # W3's process loads two cuFile copies (vllm-venv wheel via torch, CUDA 12.8's 1.13.1 for stream I/O); the
    # stream calls go to the latter (E36 GDSight log; the first corpus run probed the wheel and saw no cuFile calls)
    w3_0x7)       DIR=$S/w3; CFLIB=$L113/libcufile.so.1.13.1; CMD="$HOME/vllm-venv/bin/python $S/w3/stream_io.py --flags 0x7" ;;
    w3_0xF)       DIR=$S/w3; CFLIB=$L113/libcufile.so.1.13.1; CMD="$HOME/vllm-venv/bin/python $S/w3/stream_io.py --flags 0xF" ;;
    w4_base)      DIR=$S/w4; CMD="$HOME/survey-venv/bin/python $S/w4/load_ckpt.py /mnt/nvme1/gdsight-survey/ckpt7b" ;;
    w4_noreg)     DIR=$S/w4; CMD="$HOME/survey-venv/bin/python $S/w4/load_ckpt.py /mnt/nvme1/gdsight-survey/ckpt7b --no-register" ;;
    w4_nogds)     DIR=$S/w4; CMD="$HOME/survey-venv/bin/python $S/w4/load_ckpt.py /mnt/nvme1/gdsight-survey/ckpt7b --nogds" ;;
    w5_base)      DIR=$S/w5; CMD="env KVIKIO_NTHREADS=4 $HOME/survey-venv/bin/python $S/w5/read_file.py --file /mnt/nvme1/gdsight-survey/gdsio_write.dat" ;;
    pipe_serial)   DIR=$B; CMD="$HOME/survey-venv/bin/python $B/nvtx_pipeline.py --mode serial" ;;
    pipe_prefetch) DIR=$B; CMD="$HOME/survey-venv/bin/python $B/nvtx_pipeline.py --mode prefetch" ;;
    pipe_hidden)   DIR=$B; CMD="$HOME/survey-venv/bin/python $B/nvtx_pipeline.py --mode prefetch --compute-ms 80" ;;
    pipe_threads)  DIR=$B; CMD="env KVIKIO_NTHREADS=8 $HOME/survey-venv/bin/python $B/nvtx_pipeline.py --mode prefetch" ;;
    pipe_small)    DIR=$B; CMD="$HOME/survey-venv/bin/python $B/nvtx_pipeline.py --mode prefetch --read-size 4096 --steps 6" ;;
    vload_fst)    CFG=$HOME/repro/survey/cfg/base.json; DIR=$B
                  CMD="$HOME/vllm-venv/bin/python $B/vllm_load.py /mnt/nvme1/gdsight-survey/ckpt7b --load-format fastsafetensors" ;;
    vload_noreg)  CFG=$HOME/repro/survey/cfg/base.json; DIR=$B
                  CMD="env PYTHONPATH=$B/no_register $HOME/vllm-venv/bin/python $B/vllm_load.py /mnt/nvme1/gdsight-survey/ckpt7b --load-format fastsafetensors" ;;
    vload_st)     CFG=$HOME/repro/survey/cfg/base.json; DIR=$B
                  CMD="$HOME/vllm-venv/bin/python $B/vllm_load.py /mnt/nvme1/gdsight-survey/ckpt7b --load-format safetensors" ;;
    lmc_0x7|lmc_0xF) KIND=lmc; DIR=$B; CMD="" ;;
    # fourth held-out batch (FINDINGS O2, C10, C12)
    dali_gds)     DIR=$B; CMD="$HOME/survey-venv/bin/python $B/dali_read.py /mnt/nvme1/gdsight-survey/npy2m" ;;
    ds_gds)       mkdir -p $HOME/repro/survey/e4; DIR=$HOME/repro/survey/e4; PRE="rm -rf /mnt/nvme1/gdsight-survey/ds/swap $HOME/repro/survey/e4/local_cufile.json"
                  CMD="env CUDA_HOME=/usr/local/cuda-12.8 $HOME/ds-venv/bin/python $B/ds_zero_offload.py /mnt/nvme1/gdsight-survey/ds/swap --gds --layers 16 --steps 6" ;;
    # fifth held-out batch (FINDINGS C9, O6, C11)
    makani_gds)   DIR=$B; PRE="rm -f /mnt/nvme1/gdsight-survey/makani_rollout.h5"
                  CMD="env LD_LIBRARY_PATH=$HOME/hdf5-gds/lib:/usr/local/cuda-12.8/lib64 HDF5_PLUGIN_PATH=$HOME/vfd-gds-hpcio-cu128/lib $HOME/makani-venv/bin/python $B/makani_rollout.py --gds --steps 6" ;;
    fp_gds)       mkdir -p $HOME/repro/survey/e4; DIR=$HOME/repro/survey/e4; PRE="rm -rf $HOME/repro/survey/e4/local_cufile.json /mnt/nvme1/gdsight-survey/ds/fp && mkdir -p /mnt/nvme1/gdsight-survey/ds/fp"
                  CMD="env CUDA_HOME=/usr/local/cuda-12.8 $HOME/ds-venv/bin/python $B/ds_fastpersist.py /mnt/nvme1/gdsight-survey/ds/fp --mode gds --reps 1" ;;
    zarr_gdsstore) DIR=/tmp; CMD="$HOME/zarr-venv/bin/python $B/zarr_gpu_read.py read /mnt/nvme1/gdsight-survey/zarr/z16384_c256_s4096_none.zarr --mode gdsstore --check" ;;
    it_cufile)    CFG=$HOME/repro/survey/cfg/base.json; DIR=$B
                  CMD="env INSTANTTENSOR_BACKEND=CUFILE $HOME/vllm-venv/bin/python $B/vllm_load.py /mnt/nvme1/gdsight-survey/ckpt7b --load-format instanttensor" ;;
    f5big)        DIR=$B; CMD="$B/h5_gpu_read_h523 /mnt/nvme1/gdsight-survey/h5/chunk256k.h5 default gds" ;;
    *) return 1 ;;
  esac
}
ALL="w1_base w1_rowchunk w1_cacheoff w1_sec2 w2_base w2_fix w3_0x7 w3_0xF w4_base w4_noreg w4_nogds w5_base
     pipe_serial pipe_prefetch pipe_hidden pipe_threads pipe_small
     vload_fst vload_noreg vload_st lmc_0x7 lmc_0xF f5big"
CASES=${*:-$ALL}

for c in $CASES; do
  case_def "$c" || { log "unknown case $c"; continue; }
  o=$D/$c; nc=$D/$c.cufile-nvtx.json; nvtxcfg "$CFG" "$nc"
  if [ $KIND = lmc ]; then
    fl=${c#lmc_}
    # base: one untraced LMCache round (server + vLLM client), flags set by lmc_runs.sh itself
    cold; t0=$(date +%s.%N)
    REPS=1 ARMS=gds_$fl TAG= timeout $TMO bash $B/lmc_runs.sh /mnt/nvme1/gdsight-survey/ckpt7b "$o.base.jsonl" > "$o.base.out" 2>&1
    log "$c base rc=$? wall=$(python3 -c "print(round($(date +%s.%N)-$t0,2))") $(tail -1 "$o.base.jsonl" 2>/dev/null | cut -c1-160)"
    # nsys: the whole server + client process tree
    cold; echo 0 | sudo tee $TR > /dev/null; t0=$(date +%s.%N)
    sudo timeout $TMO "$NSYS" profile --run-as="$(id -un)" -o "$o.nsys" --force-overwrite=true "${NSYS_OPTS[@]}" \
      env HOME=$HOME PATH=$PATH CUFILE_ENV_PATH_JSON=$nc REPS=1 ARMS=gds_$fl bash $B/lmc_runs.sh /mnt/nvme1/gdsight-survey/ckpt7b "$o.nsys.jsonl" \
      > "$o.nsys.out" 2>&1
    log "$c nsys rc=$? wall=$(python3 -c "print(round($(date +%s.%N)-$t0,2))") $(tail -1 "$o.nsys.jsonl" 2>/dev/null | cut -c1-160)"
    echo 1 | sudo tee $TR > /dev/null
    # gdsight: the server traced (lmc_trace.sh), cuFile 1.13 from CUDA 12.8 as in E31's cf113 arm
    sudo ln -sfn "$L113/libcufile.so.1.13.1" "$LCF"
    sudo ln -sfn "$HOME/vllm-venv/lib/python3.12/site-packages/nvidia/cuda_runtime/lib/libcudart.so.12" "$LCR"
    setflags "$fl"; cold; t0=$(date +%s.%N)
    LMC_LD=$L113 PREFIX=$PREFIX timeout $TMO bash $B/lmc_trace.sh "$o.pfw.gz" > "$o.gdsight.out" 2>&1
    log "$c gdsight rc=$? wall=$(python3 -c "print(round($(date +%s.%N)-$t0,2))") $(cat "$o.client.json" 2>/dev/null | cut -c1-160)"
    setflags 0x7; sudo ln -sfn "$ORIG_CF" "$LCF"; sudo ln -sfn "$ORIG_CR" "$LCR"
    continue
  fi
  # base, with the dynamic linker reporting every library it initializes (always run: the GDSight arms need its list)
  cold; t0=$(date +%s.%N)
  (cd "$DIR" && LD_DEBUG=libs LD_DEBUG_OUTPUT=$o.ld CUFILE_ENV_PATH_JSON=$CFG timeout $TMO bash -c "exec $CMD") > "$o.base.out" 2>&1
  log "$c base rc=$? wall=$(python3 -c "print(round($(date +%s.%N)-$t0,2))")"
  cat "$o".ld.* 2>/dev/null | sed -n 's/.*calling init: \(.*\)$/\1/p' | sort -u > "$o.libs"; rm -f "$o".ld.*
  cf=$(grep -m1 'libcufile\.so' "$o.libs"); cr=$(grep -m1 'libcudart\.so' "$o.libs")
  [ -n "$CFLIB" ] && cf=$CFLIB
    [ "$(grep -c 'libcufile\.so' "$o.libs")" -gt 1 ] && log "$c WARNING several libcufile loaded: $(grep 'libcufile\.so' "$o.libs" | paste -sd ' ')"
  log "$c libs cufile=${cf:-none} cudart=${cr:-none}"
  # nsys
  if want nsys; then
    cold; echo 0 | sudo tee $TR > /dev/null; t0=$(date +%s.%N)
    sudo timeout $TMO "$NSYS" profile --run-as="$(id -un)" -o "$o.nsys" --force-overwrite=true "${NSYS_OPTS[@]}" \
      env HOME=$HOME PATH=$PATH CUFILE_ENV_PATH_JSON=$nc bash -c "cd $DIR && exec $CMD" > "$o.nsys.out" 2>&1
    log "$c nsys rc=$? wall=$(python3 -c "print(round($(date +%s.%N)-$t0,2))")"
    echo 1 | sudo tee $TR > /dev/null
  fi
  # GDSight probe links follow the libraries this case loads (for the gdsight and both arms)
  [ -n "$cf" ] && sudo ln -sfn "$(readlink -f "$cf")" "$LCF"
  [ -n "$cr" ] && sudo ln -sfn "$(readlink -f "$cr")" "$LCR"
  # The tracer's launcher splits the command on whitespace without shell unquoting, so CMD goes in as plain words
  # (absolute paths, no quoting); the app's own exit status is read back from the tracer log.
  if want gdsight; then
    cold; t0=$(date +%s.%N)
    (cd "$DIR" && CUFILE_ENV_PATH_JSON=$CFG TIMEOUT=$TMO bash $B/trace_cmd.sh -p "$PREFIX" -o "$o.pfw.gz" -- $CMD) \
      > "$o.gdsight.out" 2>&1
    log "$c gdsight rc=$? wall=$(python3 -c "print(round($(date +%s.%N)-$t0,2))") size=$(stat -c %s "$o.pfw.gz" 2>/dev/null) $(appstatus "$o.log")"
  fi
  # both: Nsight Systems running inside the GDSight tracer, so one run is seen by both tools (the tracer probes
  # system-wide for the user; nsys runs the workload as the same user), for joining NVTX regions with kernel events
  if want both; then
    # the nsys command line goes into a script: the tracer's launcher would keep printf %q escapes (cuda\,nvtx)
    { echo "#!/usr/bin/env bash"; printf 'exec sudo timeout %s %q profile --run-as=%q -o %q --force-overwrite=true' \
        "$TMO" "$NSYS" "$(id -un)" "$o.both"; printf ' %q' "${NSYS_OPTS[@]}"
      printf ' env HOME=%q PATH=%q CUFILE_ENV_PATH_JSON=%q %s\n' "$HOME" "$PATH" "$nc" "$CMD"; } > "$o.both.sh"
    cold; echo 0 | sudo tee $TR > /dev/null; t0=$(date +%s.%N)
    (cd "$DIR" && TIMEOUT=$TMO bash $B/trace_cmd.sh -p "$PREFIX" -o "$o.both.pfw.gz" -- bash "$o.both.sh") \
      > "$o.both.out" 2>&1
    log "$c both rc=$? wall=$(python3 -c "print(round($(date +%s.%N)-$t0,2))") size=$(stat -c %s "$o.both.pfw.gz" 2>/dev/null) $(appstatus "$o.both.log")"
    echo 1 | sudo tee $TR > /dev/null
  fi
  sudo ln -sfn "$ORIG_CF" "$LCF"; sudo ln -sfn "$ORIG_CR" "$LCR"
done
# SQLite exports of every report (nanalyzer's first input format)
sudo chown -R "$(id -un):$(id -gn)" "$D"
for r in "$D"/*.nsys-rep; do
  "$NSYS" export --type sqlite --force-overwrite true -o "${r%.nsys-rep}.sqlite" "$r" > /dev/null 2>&1 \
    && log "exported $(basename "$r")" || log "EXPORT FAILED $(basename "$r")"
done
log CORPUS_DONE
