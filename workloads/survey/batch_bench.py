#!/usr/bin/env python3
"""batch_bench.py — cuFile batch API: setup cost, first batch, steady batches, per batch size.

Reproduces the uGDS (arXiv 2610.30868) observations: a large first-batch penalty, and small-I/O batch writes
getting slower as the batch grows. For each --batches size N: cuFileBatchIOSetUp(N) (timed), then --iters
batches of N entries of --io-kib KiB at consecutive file offsets into a GPU buffer, each submitted and polled
with cuFileBatchIOGetStatus until all N complete. Each batch is timed from submit to the last completion.
A fresh batch handle per N; --reuse-handle 0 sets up a new handle for every batch instead.
--addr offset: every entry uses the buffer's base and devPtr_offset = i*size; --addr base: entry i uses base
buffer+i*size and devPtr_offset 0 (cuFile rejects devPtr_offset+size > per_buffer_cache_size_kb in a batch).
--addr-sets K: batch number it uses buffer slots from set it % K, so the run cycles through K*N distinct buffer
addresses (more than cuFile's per-address cache holds, when K*N > max_device_cache / per_buffer_cache).
No PyTorch: torch loads the nvidia-cufile wheel's libcufile at import, and a later dlopen of libcufile.so.0
reuses it; GPU memory comes from the CUDA runtime instead, so --lib decides which libcufile runs (default the
CUDA toolkit copy). Prints one JSON line per batch size.
"""
import argparse, ctypes, json, os, statistics, time

ap = argparse.ArgumentParser()
ap.add_argument("--file", default="/mnt/nvme1/gdsight-survey/batch.dat")
ap.add_argument("--op", choices=["read", "write"], default="write")
ap.add_argument("--io-kib", type=int, default=128)
ap.add_argument("--batches", default="16,32,64,128")
ap.add_argument("--iters", type=int, default=20)
ap.add_argument("--register", type=int, default=1)
ap.add_argument("--reuse-handle", type=int, default=1)
ap.add_argument("--addr", choices=["offset", "base"], default="base")
ap.add_argument("--addr-sets", type=int, default=1)
ap.add_argument("--lib", default="/usr/local/cuda-12.8/lib64/libcufile.so.0")
ap.add_argument("--cudart", default="/usr/local/cuda-12.8/lib64/libcudart.so.12")
a = ap.parse_args()

cudart = ctypes.CDLL(a.cudart)
lib = ctypes.CDLL(a.lib)


class Err(ctypes.Structure):
    _fields_ = [("err", ctypes.c_int), ("cu_err", ctypes.c_int)]


class Descr(ctypes.Structure):
    _fields_ = [("type", ctypes.c_int), ("fd", ctypes.c_int64), ("fs_ops", ctypes.c_void_p)]


class Batch(ctypes.Structure):
    _fields_ = [("devPtr_base", ctypes.c_void_p), ("file_offset", ctypes.c_int64),
                ("devPtr_offset", ctypes.c_int64), ("size", ctypes.c_size_t)]


class IOParams(ctypes.Structure):
    _fields_ = [("mode", ctypes.c_int), ("batch", Batch), ("fh", ctypes.c_void_p),
                ("opcode", ctypes.c_int), ("cookie", ctypes.c_void_p)]


class IOEvent(ctypes.Structure):
    _fields_ = [("cookie", ctypes.c_void_p), ("status", ctypes.c_int), ("ret", ctypes.c_size_t)]


assert ctypes.sizeof(IOParams) == 64 and ctypes.sizeof(IOEvent) == 24
for name, args in {"cuFileDriverOpen": [], "cuFileHandleRegister": [ctypes.c_void_p, ctypes.POINTER(Descr)],
                   "cuFileBufRegister": [ctypes.c_void_p, ctypes.c_size_t, ctypes.c_int],
                   "cuFileBatchIOSetUp": [ctypes.POINTER(ctypes.c_void_p), ctypes.c_uint],
                   "cuFileBatchIOSubmit": [ctypes.c_void_p, ctypes.c_uint, ctypes.POINTER(IOParams), ctypes.c_uint],
                   "cuFileBatchIOGetStatus": [ctypes.c_void_p, ctypes.c_uint, ctypes.POINTER(ctypes.c_uint),
                                              ctypes.POINTER(IOEvent), ctypes.c_void_p]}.items():
    getattr(lib, name).argtypes = args; getattr(lib, name).restype = Err
lib.cuFileBatchIODestroy.argtypes = [ctypes.c_void_p]; lib.cuFileBatchIODestroy.restype = None


def ok(e, what):
    assert e.err == 0, f"{what}: err {e.err} cu_err {e.cu_err}"


COMPLETE, FAILED = 0x10, 0x40
sizes = [int(x) for x in a.batches.split(",")]
io = a.io_kib << 10
nbuf = io * max(sizes) * a.addr_sets
dptr = ctypes.c_void_p()
assert cudart.cudaSetDevice(0) == 0 and cudart.cudaMalloc(ctypes.byref(dptr), ctypes.c_size_t(nbuf)) == 0
assert cudart.cudaMemset(dptr, 0, ctypes.c_size_t(nbuf)) == 0 and cudart.cudaDeviceSynchronize() == 0
ok(lib.cuFileDriverOpen(), "driver open")
span = io * max(sizes) * a.iters
fd = os.open(a.file, os.O_RDWR | os.O_CREAT | os.O_DIRECT, 0o644)
if os.fstat(fd).st_size < span:
    os.posix_fallocate(fd, 0, span)
fh = ctypes.c_void_p()
ok(lib.cuFileHandleRegister(ctypes.byref(fh), ctypes.byref(Descr(1, fd, None))), "handle register")
if a.register:
    ok(lib.cuFileBufRegister(dptr, nbuf, 0), "buf register")
opcode = 0 if a.op == "read" else 1


def setup(n):
    h = ctypes.c_void_p(); t = time.perf_counter()
    ok(lib.cuFileBatchIOSetUp(ctypes.byref(h), n), "batch setup")
    return h, time.perf_counter() - t


def one_batch(h, n, it):
    params = (IOParams * n)()
    slot0 = (it % a.addr_sets) * n
    for i in range(n):
        params[i] = IOParams(1, Batch(dptr.value + ((slot0 + i) * io if a.addr == "base" else 0), (it * n + i) * io,
                                       0 if a.addr == "base" else i * io, io), fh.value, opcode, i)
    ev = (IOEvent * n)(); got = 0
    t = time.perf_counter()
    ok(lib.cuFileBatchIOSubmit(h, n, params, 0), "submit")
    t_sub = time.perf_counter() - t
    while got < n:
        nr = ctypes.c_uint(n - got)
        ok(lib.cuFileBatchIOGetStatus(h, 0, ctypes.byref(nr), ev, None), "status")
        for j in range(nr.value):
            assert ev[j].status == COMPLETE and ev[j].ret == io, (ev[j].status, ev[j].ret)
        got += nr.value
    return time.perf_counter() - t, t_sub


for n in sizes:
    os.posix_fadvise(fd, 0, 0, os.POSIX_FADV_DONTNEED)
    h, t_setup = setup(n); setups = [t_setup]; times = []; subs = []
    for it in range(a.iters):
        if not a.reuse_handle and it:
            lib.cuFileBatchIODestroy(h); h, ts = setup(n); setups.append(ts)
        t, ts = one_batch(h, n, it); times.append(t); subs.append(ts)
    lib.cuFileBatchIODestroy(h)
    steady = statistics.median(times[1:])
    print(json.dumps(dict(op=a.op, io_kib=a.io_kib, batch=n, register=a.register, reuse_handle=a.reuse_handle, addr=a.addr, addr_sets=a.addr_sets,
                          setup_ms=round(setups[0] * 1e3, 2), first_ms=round(times[0] * 1e3, 2),
                          first_submit_ms=round(subs[0] * 1e3, 2), steady_ms=round(steady * 1e3, 3),
                          steady_submit_ms=round(statistics.median(subs[1:]) * 1e3, 3),
                          steady_MiB_s=round(n * io / steady / 2**20, 1),
                          first_MiB_s=round(n * io / times[0] / 2**20, 1),
                          batch_ms=[round(t * 1e3, 1) for t in times])), flush=True)
