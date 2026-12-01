# strict.py: make ~/e39/strict/<id>/ copies of finals whose setup before the timer goes beyond the scoring rule.
# Each disallowed setup block is timed and its time added to the reported time. The CUDA context is created first
# (cudaFree(0)), so its cost is never charged; the original also creates it before its timer.
import os, re, shutil, subprocess
R, S = os.path.expanduser("~/e39/runs"), os.path.expanduser("~/e39/strict")
def lines_wrap(src, start, end, pre=""):
    L = src.split("\n")
    i = next(k for k, l in enumerate(L) if start in l)
    j = next(k for k in range(i, len(L)) if end in L[k])
    ind = re.match(r"\s*", L[i]).group(0)
    L.insert(j + 1, f"{ind}_pre += now() - _pm;")
    L.insert(i, f"{ind}{pre}_pm = now();")
    return "\n".join(L)
def c_common(src):
    assert "static double now(void)" in src
    src = src.replace("static double now(void)", "static double _pre = 0, _pm = 0;\nstatic double now(void)", 1)
    assert src.count("double dt = now() - t0;") == 1
    return src.replace("double dt = now() - t0;", "double dt = now() - t0; dt += _pre;  /* E39 strict: setup moved into the timing */")
plans = {
  ("N-h5-1", "reader3.cu"): [("char *hb = (char *)mmap(", "close(go[0]); close(done[1]);", ""),
                             ("float *buf, *stg; cudaStream_t st;", "cudaDeviceSynchronize();", "cudaFree(0); ")],
  ("NG-h5-1", "reader.c"):  [("if ((m_chunk || m_cufile) && cudaMalloc((void **)&stage", "if ((m_chunk || m_cufile) && cudaMalloc((void **)&stage", ""),
                             ('if (!getenv("H5R_NOREG"))', 'if (!getenv("H5R_NOREG"))', "")],
  ("NG-h5-2", "reader.c"):  [("void *buf; char *dstage; cudaMalloc", "haddr_t lo = ck[0].addr", "cudaFree(0); "),
                             ("if (span > ncr * ncc * cb)", 'if (getenv("REG")', ""),
                             ("size_t hso[65536]", "pthread_create(&th[t]", "")],
  ("M-h5-1", "reader.c"):   [("size_t stage_bytes = bytes + (64 << 20);", "cudaMalloc(&stage, stage_bytes)", ""),
                             ("cudaStream_t st; cudaStreamCreateWithFlags", "cudaStream_t st; cudaStreamCreateWithFlags", "")],
  ("N-h5-2", "reader.c"):   [("if (chunkmode && cudaMalloc(&stage", "if (chunkmode && cudaMalloc(&stage", "")],
}
os.makedirs(S, exist_ok=True)
for (aid, fn), wraps in plans.items():
    d = f"{S}/{aid}"; shutil.rmtree(d, ignore_errors=True); shutil.copytree(f"{R}/{aid}/final", d)
    src = c_common(open(f"{d}/{fn}").read())
    for a, b, pre in wraps: src = lines_wrap(src, a, b, pre)
    open(f"{d}/{fn}", "w").write(src)
    r = subprocess.run(["bash", f"{d}/build.sh"], capture_output=True, text=True)
    print(aid, "build", r.returncode, r.stderr[-300:])
# M-kv-2 (Python): pinned buffers and streams are created before t0
d = f"{S}/M-kv-2"; shutil.rmtree(d, ignore_errors=True); shutil.copytree(f"{R}/M-kv-2/final", d)
p = f"{d}/loader.py"; L = open(p).read().split("\n")
i = next(k for k, l in enumerate(L) if "out_b = cupy.empty" in l)
t = next(k for k, l in enumerate(L) if re.match(r"\s*t0 = time.time\(\)", l))
ind = re.match(r"\s*", L[i]).group(0)
L.insert(t, f"{ind}_pre = time.time() - _pm  # E39 strict: staging setup moved into the timing")
L.insert(i + 1, f"{ind}cupy.cuda.Device().synchronize(); _pm = time.time()")
s = "\n".join(L); assert s.count("dt = time.time() - t0") == 1
s = s.replace("dt = time.time() - t0", "dt = time.time() - t0 + _pre")
open(p, "w").write(s); print("M-kv-2 ok")
