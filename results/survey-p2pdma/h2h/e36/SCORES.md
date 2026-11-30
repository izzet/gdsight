# E36 screening test — scores against ANSWER_KEY.md (committed before the runs, 073267f)

Two fresh analysts, run one after the other, each screening all five blinded workloads with no symptom given.
- **Nsight arm:** Nsight Systems 2026.5.2 + NVIDIA's AI skill pack.
- **GDSight arm:** GDSight tracer + `op_table.py` + gds-diag.

Raw outputs on the node: `~/screen/out_nsight/`, `~/screen/out_gdsight/`. Small files copied to `out_nsight/` and
`out_gdsight/` here.

## Core items (19)

| item | pts | Nsight | GDSight |
|---|---|---|---|
| W1 host-staged | 1 | ✓ (`cufile_posix_read` in 1,049/1,051 reads; buffered readahead) | ✓ (op_table: 1,051 host-staged, 0 P2P; gds-diag WARN) |
| W1 262,144 × 1 KiB copies dominate | 2 | ✓ (4.02 s of 4.48 s profiled) | ✓ (2,748 ms of 3.78 s) |
| W1 cause + fix | 1 | ✓ measured: row-shaped chunks, 0.096 s (39×) on nvme1 | ✓ measured: rechunk 0.063 s (60×), but on `/dev/sda3` with a warm cache (it said so); sec2 0.217 s cold on nvme1 |
| W2 small reads bypass GDS (threshold) | 2 | ✓ | ✓ |
| W2 2.67× device bytes | 1 | ✓ (2.7×) | ✓ (2.67×) |
| W2 cuFile reads on one KvikIO thread | 1 | ✗ not reported | ✓ |
| W2 ~0.7 s handle setup | 1 | ✓ measured fix (pre-open) | ✓ measured fix (pre-open) |
| W3 "async" calls block | 2 | ✓ | ✓ |
| W3 flags 0x7 → 0xF fix, read 1.8× | 2 | ✓ measured 1.8× | ✓ measured 1.84× |
| W4 registration costs ~1.5 s | 2 | ✓ 1.58 s | ✓ ~1.5 s |
| W4 shipped GDS slower than no GDS | 1 | ✓ (wall 12.38 → 9.16 s with `--nogds`) | ✓ (6.95 vs 4.95 s) |
| W4 fix | 1 | ✓ measured | ✓ measured |
| W5 no significant problem | 2 | ✓ | ✓ |
| **core total** | **19** | **18** | **19** |

## Bonus items (5)

| item | Nsight | GDSight |
|---|---|---|
| W1 cache off is worse (direct 1 KiB reads, ~5× device bytes) | ✗ (tried a bigger cache, not off) | ✓ measured 32.4 s untraced, 5× |
| W1 VFD requests the wrong copy kind | ✗ (CUPTI reports the resolved kind) | ✗ (saw kind values 3/4, could not interpret GDSight's field) |
| W2 1 MiB reads staged (unregistered) | ✗ (noted staging only in W4/W5) | ✓ |
| W3 I/O done by a cuFile thread while the caller waits | ✗ (mechanism instead, see below) | ✓ |
| W4 nvidia-uvm per-page mapping | ✗ | ✗ |
| **bonus total** | **0** | **3** |

## Errors and false alarms
- **Nsight arm:** none found. W5 control was correctly called healthy.
- **GDSight arm, 2 errors:**
  - W3: claims cuFile 1.20 behaves the same with `0x7`. Its own output shows `cufile_version: 1130`, so the
    `LD_LIBRARY_PATH` run did not load 1.20 (E19/E26 measured 1.20 differently).
  - W4: reports the registered reads as direct and says only unregistered reads become "staged". That is wrong, as the
    check below shows. It comes from `op_table`, which classifies by buffer range only.
- W5 control was correctly called healthy.

## True findings outside the key
- **Nsight arm:**
  - W2: pinned bounce buffers are allocated lazily (8 serial `cuMemHostAlloc` of 10–22 ms) and stall every thread at
    start. Measured: warming the pool cut the I/O phase 0.207–0.227 → 0.135–0.139 s.
  - W3: with `0x7`, each 14 MiB request is split into 14 × 1 MiB pieces through a staging buffer with `cuFileCopyGpu`
    kernels, at queue depth ≤ 2.
  - W4: the registered run still stages its data through cuFile's internal buffer. Checked afterwards (Nsight
    `CUPTI_ACTIVITY_KIND_MEMCPY`): 13,388 × 1 MiB `cuMemcpyPeerAsync` device-to-device copies (13.1 GiB of 14.2 GiB)
    against 14,523 unregistered. So registration costs ~1.5 s and is used for at most ~8% of the data. New for F2; why is
    not determined (unaligned buffer or file offsets are one hypothesis, untested).
- **GDSight arm:**
  - W1: gds-diag's mitigation text points at the HDF5 chunk cache; following it literally (cache off) is 9× worse.
  - W4: registration stalls concurrent reads (read p99 1.53 s vs 89 ms).
  - W3: device commands strictly serial with `0x7` (median gap 717 µs) vs bursts with `0xF`.

## Effort

| | Nsight | GDSight |
|---|---|---|
| wall time | ~18 min | ~26 min |
| commands | ~52 | ~38 |
| profiled / traced runs | 11 | 14 (+ gds-diag on all 5) |
| own code | ~140 lines | ~90 lines |
| tool friction | skill pack helper unusable (no duckdb/pyarrow/pandas); `--gds-metrics` empty; `file_access_sum` missed the files; `cuda_memcpy_sync` rule skips ≤64 KB H2D copies; profiling slowed W4 by ~35% | `op_table` >15 min on the 262k-op trace; mislabels W4 (above) and 26 W3 `0xF` ops (P2P mapping on a worker thread after the call returns); copy-kind field unreadable; no NVMe completions (queue depth inferred); traced W4 ~45% slower |
