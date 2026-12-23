#!/usr/bin/env python
import argparse, os, threading, time

os.environ.setdefault("KVIKIO_GDS_THRESHOLD", "16384")
import cupy, kvikio

ABASE = 0
BBASE = 1 << 30

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--path", default="/mnt/nvme1/gdstrace-smoke/ovh.dat")
    ap.add_argument("--threads", type=int, default=8)
    ap.add_argument("--na", type=int, default=200)
    ap.add_argument("--sa", type=int, default=1<<20)
    ap.add_argument("--nb", type=int, default=2000)
    ap.add_argument("--sb", type=int, default=3072)

    ap.add_argument("--coalesce", type=int, default=0)
    ap.add_argument("--preopen", type=int, default=0)
    ap.add_argument("--register", type=int, default=0)
    a = ap.parse_args()
    if a.preopen:
        import kvikio.cufile_driver as d; d.driver_open()

    ops = []
    if a.coalesce > 0:
        total_b = a.nb * a.sb
        nchunks = (total_b + a.coalesce - 1) // a.coalesce
        a_ops = [(ABASE + j*(4<<20), a.sa) for j in range(a.na)]
        b_ops = [(BBASE + k*a.coalesce, a.coalesce) for k in range(nchunks)]
        ia = ib = 0; ratio = max(1, len(b_ops) // max(1, len(a_ops)))
        while ia < len(a_ops) or ib < len(b_ops):
            for _ in range(ratio):
                if ib < len(b_ops): ops.append(b_ops[ib]); ib += 1
            if ia < len(a_ops): ops.append(a_ops[ia]); ia += 1
    else:
        for i in range(a.nb):
            ops.append((BBASE + i*65536 + 3072, a.sb))
            if i % (max(1, a.nb//a.na)) == 0 and len(ops) < a.na+a.nb:
                j = i // max(1, a.nb//a.na)
                if j < a.na: ops.append((ABASE + j*(4<<20), a.sa))
    bsz = max(a.sb, a.coalesce)

    chunks = [ops[t::a.threads] for t in range(a.threads)]
    bufA = [cupy.empty(a.sa, dtype=cupy.uint8) for _ in range(a.threads)]
    bufB = [cupy.empty(bsz, dtype=cupy.uint8) for _ in range(a.threads)]
    if a.register:
        for b in bufA: kvikio.memory_register(b)
    def work(t, f):
        for off, sz in chunks[t]:
            buf = bufA[t] if sz == a.sa else bufB[t]
            f.read(buf, sz, off)
    t0 = time.time()
    with kvikio.CuFile(a.path, "r") as f:
        ths = [threading.Thread(target=work, args=(t, f)) for t in range(a.threads)]
        for th in ths: th.start()
        for th in ths: th.join()
    dt = time.time() - t0
    print(f"LOADER na={a.na} sa={a.sa} nb={a.nb} sb={a.sb} threads={a.threads} ops={len(ops)} in {dt:.3f}s")

if __name__ == "__main__":
    main()
