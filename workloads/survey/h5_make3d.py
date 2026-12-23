#!/usr/bin/env python3
"""h5_make3d.py — write a 3-D float32 dataset "data" (value = linear index mod 2^24, as legate_h5.py make) with a
given chunk shape, for the 3-D part of F5 (E11). Usage: h5_make3d.py OUT.h5 T Y X CT CY CX  (CT=0: contiguous)"""
import sys
import numpy as np, h5py
out, T, Y, X, CT, CY, CX = sys.argv[1], *map(int, sys.argv[2:8])
with h5py.File(out, "w") as f:
    d = f.create_dataset("data", (T, Y, X), dtype="f4", chunks=(CT, CY, CX) if CT else None)
    for t in range(T):
        base = np.int64(t) * Y * X
        d[t] = ((base + np.arange(Y * X, dtype=np.int64)) % (1 << 24)).astype(np.float32).reshape(Y, X)
print(out, (T, Y, X), (CT, CY, CX))
