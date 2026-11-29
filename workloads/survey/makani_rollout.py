#!/usr/bin/env python3
"""makani_rollout.py — Makani's inference RolloutBuffer writing forecasts to HDF5, with and without its GDS path.

Drives makani.inference.rollout_buffer.RolloutBuffer in streaming mode the way Makani's inferencer does: for each
of --samples initial conditions and each lead time 0..--steps, one update() with a (1, 1, C, H, W) float32 GPU
tensor, which writes that slab into the "fields" dataset. --gds opens the file with the out-of-tree HDF5 "gds"
VFD (Makani's enable_gds=True: write_direct is handed a numpy view of the GPU tensor and the VFD passes the
pointer to cuFileWrite); without it h5py's default driver writes a host copy. Each slab is filled with a value
that encodes (sample, lead time, channel), and --verify reads the file back with the default driver and checks
every slab. Defaults: 73 channels on the 0.25-degree 721 x 1440 grid (Makani's SFNO setup), 303 MB per update.

The "gds" driver is registered with h5py here (Makani's internal GDS image does the equivalent): h5py's
register_driver with a set_fapl that calls H5Pset_driver_by_name(fapl, "gds"). The VFD plugin is found through
HDF5_PLUGIN_PATH. --align sets HDF5's file alignment (what Makani does for its O_DIRECT driver, not for GDS);
--register registers the source tensor with cuFile once (the libcufile already loaded in the process). Prints one
JSON line, including how many lines cuFile appended to ./cufile.log during the run.
"""
import argparse, ctypes, ctypes.util, json, os, time

ap = argparse.ArgumentParser()
ap.add_argument("--file", default="/mnt/nvme1/gdsight-survey/makani_rollout.h5")
ap.add_argument("--samples", type=int, default=2)
ap.add_argument("--steps", type=int, default=8)
ap.add_argument("--channels", type=int, default=73)
ap.add_argument("--lat", type=int, default=721)
ap.add_argument("--lon", type=int, default=1440)
ap.add_argument("--gds", action="store_true")
ap.add_argument("--verify", action="store_true")
ap.add_argument("--align", type=int, default=0, help="HDF5 file alignment (h5py alignment_interval) for datasets >= 1 MiB")
ap.add_argument("--register", action="store_true", help="cuFileBufRegister the GPU tensor once before the writes")
ap.add_argument("--hdf5-lib", default=os.path.expanduser("~/hdf5-gds/lib/libhdf5.so"))
a = ap.parse_args()

import numpy as np  # noqa: E402
import torch  # noqa: E402
import h5py  # noqa: E402

if a.gds and "gds" not in h5py.registered_drivers():
    lib = ctypes.CDLL(a.hdf5_lib)
    lib.H5Pset_driver_by_name.argtypes = [ctypes.c_int64, ctypes.c_char_p, ctypes.c_char_p]
    lib.H5Pset_driver_by_name.restype = ctypes.c_int

    def _set_fapl(plist, **kw):
        if lib.H5Pset_driver_by_name(plist.id, b"gds", None) < 0:
            raise RuntimeError("H5Pset_driver_by_name(gds) failed: is HDF5_PLUGIN_PATH set to the vfd-gds lib dir?")

    h5py.register_driver("gds", _set_fapl)

from makani.inference.rollout_buffer import RolloutBuffer  # noqa: E402

C, H, W = a.channels, a.lat, a.lon
names = [f"c{i:03d}" for i in range(C)]
lat_lon = (np.linspace(90, -90, H).tolist(), np.linspace(0, 360, W, endpoint=False).tolist())
dev = torch.device("cuda:0")
torch.cuda.init()
if os.path.exists(a.file):
    os.remove(a.file)
if a.align:
    _orig_file = h5py.File
    h5py.File = lambda *x, **k: _orig_file(*x, alignment_threshold=1 << 20, alignment_interval=a.align, **k)
log0 = sum(1 for _ in open("cufile.log", errors="replace")) if os.path.exists("cufile.log") else 0
buf = RolloutBuffer(num_samples=a.samples, batch_size=1, num_rollout_steps=a.steps, rollout_dt=6, ensemble_size=1,
                    img_shape=(H, W), local_shape=(H, W), local_offset=(0, 0), channel_names=names, lat_lon=lat_lon,
                    device=dev, output_channels=names, output_file=a.file, streaming_mode=True, enable_gds=a.gds)
chan = torch.arange(C, device=dev, dtype=torch.float32).view(1, 1, C, 1, 1)
pred = torch.empty((1, 1, C, H, W), device=dev, dtype=torch.float32)
if a.register:
    cf = ctypes.CDLL("libcufile.so.0")   # resolves to the copy already loaded in this process

    class _Err(ctypes.Structure):
        _fields_ = [("err", ctypes.c_int), ("cu_err", ctypes.c_int)]
    cf.cuFileBufRegister.argtypes = [ctypes.c_void_p, ctypes.c_size_t, ctypes.c_int]
    cf.cuFileBufRegister.restype = _Err
    e = cf.cuFileBufRegister(ctypes.c_void_p(pred.data_ptr()), pred.numel() * 4, 0)
    assert e.err == 0, (e.err, e.cu_err)
upd = []
t0 = time.perf_counter()
for s in range(a.samples):
    ts = torch.tensor([float(s)], dtype=torch.float64, device=dev)
    for idt in range(a.steps + 1):
        pred.copy_(chan + (s * 1000 + idt * 10) * 0.001)     # value encodes (sample, lead time, channel)
        torch.cuda.synchronize()
        t = time.perf_counter()
        buf.update(pred, ts, idt)
        upd.append(time.perf_counter() - t)
buf.finalize()
total = time.perf_counter() - t0
slab = C * H * W * 4
log1 = sum(1 for _ in open("cufile.log", errors="replace")) if os.path.exists("cufile.log") else 0
res = dict(workload="makani_rollout", gds=a.gds, align=a.align, register=a.register, cufile_log_lines=log1 - log0,
           cufile=os.environ.get("LD_PRELOAD", "process default"), samples=a.samples, steps=a.steps, channels=C, grid=[H, W],
           updates=len(upd), slab_bytes=slab, update_s_p50=round(sorted(upd)[len(upd) // 2], 4),
           update_s_max=round(max(upd), 4), write_s=round(sum(upd), 3), total_s=round(total, 3),
           GB_s=round(slab * len(upd) / sum(upd) / 1e9, 3))
with h5py.File(a.file, "r") as f:
    d = f["fields"]
    res["fields_offset"] = d.id.get_offset()
    res["fields_shape"] = list(d.shape)
    if a.verify:
        bad = 0
        want_c = np.arange(C, dtype=np.float32).reshape(C, 1, 1)
        for s in range(a.samples):
            for idt in range(a.steps + 1):
                got = d[s, idt, 0]
                want = want_c + np.float32((s * 1000 + idt * 10) * 0.001)
                bad += int(not np.array_equal(got, np.broadcast_to(want, got.shape)))
        res["slabs_wrong"] = bad
print(json.dumps(res), flush=True)
