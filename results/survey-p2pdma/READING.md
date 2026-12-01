# Reading notes: where GPU storage I/O hurts, and which workloads to survey next

Sources read on 2026-11-28/29 to direct the survey toward workloads that NVIDIA writes about, where a problem
is reported but not explained, and that GDSight can trace on one A100 and one NVMe drive.

## What NVIDIA is pushing

- **KV-cache offload to storage.** Dynamo's KV Block Manager (KVBM) offloads KV to host memory, local SSD and
  network storage, with NIXL as the data plane ("How to Reduce KV Cache Bottlenecks with NVIDIA Dynamo",
  developer blog, Sep 2025). The BlueField-4 CMX context-memory tier (developer blog, 2026) adds a dedicated
  "G3.5" flash tier for KV. Dynamo's docs list LMCache, SGLang HiCache and FlexKV as offload backends.
  KVBM's disk-to-device path uses NIXL's `GDS_MT` backend (ai-dynamo/dynamo #6032, #15079).
- **Model loading and cold start.** Run:ai Model Streamer (developer blog), ModelExpress, which reads local
  checkpoints "through NIXL's multithreaded GDS backend" (developer blog, Jul 2026), vLLM's fastsafetensors
  loader.
- **Checking the data path.** "How to Read Data into GPU Memory in Python with NVIDIA GPUDirect Storage"
  (Oct 22, 2026) uses cuFile statistics; "How to Check and Configure NVIDIA GPUDirect Storage for Your
  Platform" (Oct 30, 2026) introduces gds-diag and invites contributions, including checks for
  "application frameworks". Neither covers P2PDMA or per-operation visibility.
- **cuFile open-sourced** at FMS 2026 (blogs.nvidia.com, Aug 4, 2026); the linked repository was not
  reachable.
- **GPU-initiated storage (SCADA, BaM).** I/O issued from GPU kernels; out of reach for a tracer of
  cuFile calls.

## Reported problems without an explained cause

| Source | Reported | Cause given | Reachable here |
|---|---|---|---|
| uGDS (arXiv 2610.30868, Oct 2026) | GDS stream path at 40.8% of sync bandwidth; LMCache 99.6% blocked in GDS submission | GDS design | **Explained by F4** (stream flags) |
| uGDS | cuFile batch API: first batch 90.84 ms (read) / 117.65 ms (write) at batch 128; 128 KiB batch writes fall from 2,373 to 502 MiB/s as batch size grows from 16 to 128 | "we suspect cuFile also lazily allocates per-request batch state" | Yes: NIXL's `GDS` backend uses the batch API |
| uGDS | GDS small sync I/O (4 KiB) 5–6x slower than a user-space path | kernel control path | Known class; not a target |
| Range (arXiv 2610.21241, Oct 2026) | LMCache cuFile backend: same bytes as 192 objects 2.7 s, as 6,144 objects 3.8 s TTFT | per-object cost | Yes, via LMCache |
| py-kvcache (arXiv 2609.11744, Sep 2026) | LMCache disk loads 2x slower than a tuned connector | granularity, staging, scheduling | Partly |
| FlatCake (arXiv 2610.38355, Oct 2026) | Mooncake-GDS tiered KV store: SSD restores scattered by eviction order | layout | SGLang + Mooncake, heavy |
| PyTorch #147662 | GDS for `dcp.save`/`torch.save` hard to use | UX | Low value |
| DeepSpeed #7608 | ZeRO-3 NVMe offload via GDS unclear | usage | Possible (DeepNVMe) |
| LMCache #6889 (Nov 24, 2026) | GDS L1 ignores failed or short transfers, serves garbage as hits | missing check | Correctness, not I/O |

## Next workloads, in order

1. ~~Dynamo KVBM with a disk tier~~ Done (FINDINGS C5): a known issue (dynamo #12750), and KVBM is
   deprecated since Dynamo 1.5.0 and removed from `main` on 2026-11-20 (PR #18651); the successor, the KV
   Cache Controller (DEP #11673), is not public yet.
2. ~~The cuFile batch API anomaly~~ Done (FINDINGS C6): the first-batch cost is per batch slot, once per
   process, serial (~0.45 ms per slot); uGDS's guess confirmed with the mechanism. The write collapse does
   not reproduce here.
3. ~~LMCache per-object cost~~ Skipped: Range itself diagnoses it (~67 µs per object, serial host phase) and
   fixes it. After the F4 fix, LMCache's GDS round 2 is drive-bound (reads ~2.0 GiB/s; two prompts not yet stored).
3b. Done (FINDINGS C7): vLLM's native filesystem tier against LMCache's GDS tier: same per-byte rate; the
   CPU-staged path needs a DRAM tier sized to the work in flight.
4. ~~SGLang HiCache with the NIXL GDS backend~~ Done (FINDINGS C8): only SGLang 0.5.10 runs on CUDA 12; its GDS
   plugins work on host memory (no GPU-direct path), its file plugins read back from the page cache (fixed upstream
   with `O_DIRECT`), and an intermittent pre-round-2 stall is not storage and stopped reproducing.
5. Done (FINDINGS C9): HDF5 with GDS in NVIDIA products. Makani's `enable_gds` rollout output works on P2PDMA at
   the drive's write rate.
6. Done (FINDINGS F5): Legate's HDF5 reader. With its default-on GDS VFD, 2-D chunked datasets read 53–60x slower
   than with GDS off: HDF5 scatters each chunk row into GPU memory with its own `cudaMemcpy` (reproduced on the
   hpc-io VFD 1.0.3 with HDF5 1.14.5 and 2.3.0). Legate and cuPyNumeric are end of life (final release v26.06.01,
   2026-07-20; the nv-legate organization is archived), so F5 is stated against HDF5 + hpc-io vfd-gds.
