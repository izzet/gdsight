#!/bin/bash
# usage: prof.sh NAME GDSLIBDIR CMD...  (drop cache, nsys profile as root w/ ftrace block events, restore tracing_on)
name=$1; lib=$2; shift 2
N=/opt/nvidia/nsight-systems/2026.5.2/bin/nsys
sync; echo 3 | sudo tee /proc/sys/vm/drop_caches >/dev/null
echo 0 | sudo tee /sys/kernel/debug/tracing/tracing_on >/dev/null
sudo $N profile --run-as=cc --env-var=HOME=/home/cc,CUFILE_ENV_PATH_JSON=/home/cc/screen/out_nsight/cufile_nvtx.json \
  --trace=cuda,nvtx,osrt --sample=process-tree --cpuctxsw=process-tree \
  --gds-metrics=true --gds-libs-path=$lib \
  --ftrace=block/block_rq_issue,block/block_rq_complete \
  -o /home/cc/screen/out_nsight/$name --force-overwrite=true "$@"
rc=$?
echo 1 | sudo tee /sys/kernel/debug/tracing/tracing_on >/dev/null
exit $rc
