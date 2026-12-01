#!/usr/bin/env bash
# nsys_custom_probes.sh — E33: can Nsight Systems record probes a user defines by hand? Creates a tracefs kprobe on the
# P2PDMA mapping function and a uprobe with arguments on cuFile 1.20's cuFileRead, records them with
# `nsys --ftrace=kprobes/...,uprobes/...` around gdsio GPU-direct (-x 0) and CPU (-x 1) reads, then removes the probes and
# restores tracing_on. Usage: bash nsys_custom_probes.sh OUTDIR
set -u
D=$1; mkdir -p "$D"; D=$(cd "$D" && pwd)
N=/opt/nvidia/nsight-systems/2026.5.2/bin/nsys; G=/usr/local/cuda-13.5/gds/tools/gdsio
L=/usr/local/cuda-13.5/targets/x86_64-linux/lib/libcufile.so.1.20.0; OFF=0x$(readelf -Ws --dyn-syms "$L" | awk '$8=="cuFileRead"{print $2; exit}')
CFG=$HOME/driver-upgrade/cufile-1.20-p2pdma.json
T=/sys/kernel/debug/tracing
cleanup() {
  echo 0 | sudo tee $T/events/kprobes/gdsh_p2p/enable $T/events/uprobes/gdsh_cufileread/enable >/dev/null 2>&1
  sudo sh -c "echo -:kprobes/gdsh_p2p >> $T/kprobe_events" 2>/dev/null
  sudo sh -c "echo -:uprobes/gdsh_cufileread >> $T/uprobe_events" 2>/dev/null
  echo 1 | sudo tee $T/tracing_on >/dev/null
}
trap cleanup EXIT
# x86-64 SysV: cuFileRead(fh=%di, buf=%si, size=%dx, file_offset=%cx, buf_offset=%r8)
# (appending with `tee -a` was refused with EINVAL here; a shell `>>` works)
sudo sh -c "echo 'p:kprobes/gdsh_p2p __pci_p2pdma_update_state' >> $T/kprobe_events" || exit 1
sudo sh -c "echo 'p:uprobes/gdsh_cufileread $L:$OFF buf=%si:x64 size=%dx:u64 off=%cx:s64' >> $T/uprobe_events" || exit 1
sudo cat $T/kprobe_events $T/uprobe_events > "$D/probes.txt"
echo 0 | sudo tee $T/tracing_on >/dev/null   # nsys reads tracing_on=1 as "ftrace in use"
for x in 0 1; do
  sync; echo 3 | sudo tee /proc/sys/vm/drop_caches >/dev/null
  sudo env CUFILE_ENV_PATH_JSON=$CFG LD_LIBRARY_PATH=$(dirname "$L") "$N" profile -o "$D/gdsio_x$x" --force-overwrite=true \
    -t none -s none --cpuctxsw=none --ftrace=kprobes/gdsh_p2p,uprobes/gdsh_cufileread,nvme/nvme_setup_cmd \
    "$G" -f /mnt/nvme1/gdsight-survey/gdsio_write.dat -d 0 -w 1 -s 256M -i 1M -x $x -I 0 > "$D/gdsio_x$x.out" 2>&1
  sudo "$N" export --type sqlite --force-overwrite true -o "$D/gdsio_x$x.sqlite" "$D/gdsio_x$x.nsys-rep" >/dev/null 2>&1
done
sudo chown -R "$(id -un):$(id -gn)" "$D"
