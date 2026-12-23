#!/usr/bin/env python3
"""stream_async_bench.py — does cuFile's stream API return before the I/O is done?

Calls cuFileWriteAsync then cuFileReadAsync (the way LMCache's GDS tier does: cufile-python bindings,
registered GPU buffer, registered CUDA stream, size/offset passed by pointer) for --chunks chunks of
--chunk-mib MiB, all on one stream, and reports for each direction: total time spent inside the
calls, and total time until the stream completes. If the calls return early, "in calls" is small and
the work completes on the stream; if they block, "in calls" is about the whole time.
--flags is the cuFileStreamRegister flags value (LMCache uses 0x7; 0xF adds page-aligned inputs;
-1 skips stream registration).
"""
import argparse, ctypes, json, os, time

ap = argparse.ArgumentParser()
ap.add_argument("--file", default="/mnt/nvme1/gdsight-survey/stream_async.dat")
ap.add_argument("--chunks", type=int, default=64)
ap.add_argument("--chunk-mib", type=int, default=14)
ap.add_argument("--flags", type=lambda s: int(s, 0), default=0x7)
a = ap.parse_args()

import torch  # noqa: E402
from cufile.bindings import libcufile, CUfileError, cuFileDriverOpen, cuFileHandleRegister, cuFileBufRegister  # noqa: E402

for fn in ("cuFileReadAsync", "cuFileWriteAsync"):
    getattr(libcufile, fn).argtypes = [ctypes.c_void_p, ctypes.c_void_p, ctypes.POINTER(ctypes.c_size_t),
                                       ctypes.POINTER(ctypes.c_int64), ctypes.POINTER(ctypes.c_int64),
                                       ctypes.POINTER(ctypes.c_int64), ctypes.c_void_p]
    getattr(libcufile, fn).restype = CUfileError
libcufile.cuFileStreamRegister.argtypes = [ctypes.c_void_p, ctypes.c_uint]
libcufile.cuFileStreamRegister.restype = CUfileError

torch.cuda.init(); dev = torch.device("cuda:0")
n = a.chunk_mib << 20
buf = torch.empty(n * 2, dtype=torch.uint8, device=dev)        # two slots, like a staging ring
torch.cuda.synchronize()
cuFileDriverOpen()
size = n * a.chunks
fd = os.open(a.file, os.O_RDWR | os.O_CREAT | os.O_DIRECT, 0o644)
os.ftruncate(fd, size)
h = cuFileHandleRegister(fd)
cuFileBufRegister(ctypes.c_void_p(buf.data_ptr()), buf.numel(), 0)
stream = torch.cuda.Stream(device=dev)
raw = ctypes.c_void_p(stream.cuda_stream)
if a.flags >= 0:
    e = libcufile.cuFileStreamRegister(raw, a.flags)
    assert e.err == 0, e.err
keep = []


def run(fn):
    inside = 0.0
    t0 = time.perf_counter()
    for i in range(a.chunks):
        s = ctypes.c_size_t(n); fo = ctypes.c_int64(i * n); bo = ctypes.c_int64((i % 2) * n); r = ctypes.c_int64(0)
        keep.append((s, fo, bo, r))
        t = time.perf_counter()
        e = fn(ctypes.c_void_p(h.value if hasattr(h, "value") else h), ctypes.c_void_p(buf.data_ptr()),
               ctypes.byref(s), ctypes.byref(fo), ctypes.byref(bo), ctypes.byref(r), raw)
        inside += time.perf_counter() - t
        assert e.err == 0, e.err
    t_enq = time.perf_counter() - t0
    stream.synchronize()
    total = time.perf_counter() - t0
    return dict(in_calls_s=round(inside, 3), enqueue_s=round(t_enq, 3), total_s=round(total, 3),
                GiB_s=round(size / total / 2**30, 3))


w = run(libcufile.cuFileWriteAsync)
os.posix_fadvise(fd, 0, 0, os.POSIX_FADV_DONTNEED)
rd = run(libcufile.cuFileReadAsync)
_v = ctypes.c_int(); libcufile.cuFileGetVersion(ctypes.byref(_v))
print(json.dumps(dict(cufile_version=_v.value, chunks=a.chunks, chunk_mib=a.chunk_mib, flags=hex(a.flags) if a.flags >= 0 else "unregistered",
                      write=w, read=rd)))
