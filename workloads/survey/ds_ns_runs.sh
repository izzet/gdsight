#!/usr/bin/env bash
# ds_ns_runs.sh — run inside a private mount namespace that looks like a P2PDMA-only host with the shipped cuFile
# defaults (/etc/cufile.json with use_pci_p2pdma false bind-mounted, nvidia-fs hidden), where the user enables
# P2PDMA with CUFILE_ENV_PATH_JSON. Stock vs locally fixed DeepSpeed (E4/E8): ZeRO-3 NVMe offload with GDS.
# Called by: sudo unshare -m bash -c "mount ...; su cc -c 'bash ds_ns_runs.sh OUT.jsonl'"
set -u
OUT=$1; B=$HOME/repro/survey/bin; E=$HOME/repro/survey/e4
export CUDA_HOME=/usr/local/cuda-12.8 PATH=/usr/local/cuda-12.8/bin:$PATH
cd $E
for r in $(seq 1 "${REPS:-2}"); do for arm in stock fixed; do
  rm -rf /mnt/nvme1/gdsight-survey/ds/swap local_cufile.json; sync; echo 3 | sudo tee /proc/sys/vm/drop_caches >/dev/null
  if [ $arm = fixed ]; then X="env PYTHONPATH=$HOME/ds-fix TORCH_EXTENSIONS_DIR=$HOME/.cache/torch_ext_dsfix"; else X=env; fi
  $X CUFILE_ENV_PATH_JSON=$E/user_p2p.json CUFILE_LOGFILE_PATH=$E/ns_${arm}_r$r.cufile.log \
    timeout 1200 $HOME/ds-venv/bin/python $B/ds_zero_offload.py /mnt/nvme1/gdsight-survey/ds/swap --gds --layers 16 --steps 6 > $OUT.$arm.r$r.log 2>&1
  mode=$(grep -ho "running in compatible mode\|cuFile using (NVME P2PDMA)[a-z ]*" $E/ns_${arm}_r$r.cufile.log | head -1)
  grep -h '^{' $OUT.$arm.r$r.log | python3 -c "import json,sys; d=json.loads(sys.stdin.read()); d.update(arm='$arm', rep=$r, ns='p2pdma-only, stock /etc, user json', cufile_mode='$mode'); print(json.dumps(d))" >> $OUT \
    || echo "{\"arm\": \"$arm\", \"rep\": $r, \"failed\": true}" >> $OUT
  tail -1 $OUT | cut -c1-120; tail -1 $OUT | grep -o '"step_s[^]]*]\|"cufile_mode[^,]*\|"env_after_c[^,]*'
done; done
echo DONE
