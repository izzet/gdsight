#!/usr/bin/env python3
"""make_parquet.py — write a Parquet table whose column chunks span a wide range of sizes.

16 columns: int8, int16, int32, int64, float32, float64 (two each), plus low- and high-cardinality
strings, written with pyarrow defaults (snappy, default row-group size) except --rows-per-group. Values
are random so chunks do not compress away. Prints the column-chunk size distribution.

Usage: make_parquet.py OUT.parquet [--rows N] [--rows-per-group N]
"""
import argparse, collections

import numpy as np
import pyarrow as pa
import pyarrow.parquet as pq

ap = argparse.ArgumentParser()
ap.add_argument("out")
ap.add_argument("--rows", type=int, default=64 << 20)
ap.add_argument("--rows-per-group", type=int, default=0, help="0 = pyarrow default")
a = ap.parse_args()

rng = np.random.default_rng(1)
n = a.rows
cols = {}
for t in ("int8", "int16", "int32", "int64"):
    for k in range(2):
        cols[f"{t}_{k}"] = rng.integers(np.iinfo(t).min, np.iinfo(t).max, n, dtype=t)
for t in ("float32", "float64"):
    for k in range(2):
        cols[f"{t}_{k}"] = rng.random(n, dtype=t)
words = np.array([f"w{i:05d}" for i in range(1000)])
cols["str_low"] = words[rng.integers(0, 16, n)]
cols["str_high"] = words[rng.integers(0, 1000, n)]
table = pa.table(cols)
kw = {}
if a.rows_per_group:
    kw["row_group_size"] = a.rows_per_group
pq.write_table(table, a.out, **kw)

md = pq.ParquetFile(a.out).metadata
sizes = [md.row_group(r).column(c).total_compressed_size
         for r in range(md.num_row_groups) for c in range(md.num_columns)]
offs = [md.row_group(r).column(c).data_page_offset
        for r in range(md.num_row_groups) for c in range(md.num_columns)]
b = collections.Counter()
for s in sizes:
    b["<16KiB" if s < 16 << 10 else "<1MiB" if s < 1 << 20 else "<16MiB" if s < 16 << 20 else ">=16MiB"] += 1
print(dict(rows=n, row_groups=md.num_row_groups, column_chunks=len(sizes), bytes=sum(sizes),
           chunk_size_buckets=dict(b), min=min(sizes), max=max(sizes),
           offsets_4k_aligned=sum(1 for o in offs if o % 4096 == 0)))
