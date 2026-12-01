# E38 held-out expectations (written 2026-11-30 ~10:25 UTC, before nanalyzer was run on these cases)

nanalyzer's rules were developed while looking at the E36 traces (and at E37's W1–W5 and pipe_prefetch / pipe_serial /
pipe_hidden runs), so its E36 score is a development-set score. The E37 cases below had not been analyzed with
nanalyzer when this file was committed. Expectations come from the survey's findings (FINDINGS.md) and the
workloads' design; each is scored as met / not met / not applicable after the run. Modes: Nsight report (`.nsys`),
GDSight trace, and both recorded together (`.both`).

| case | what it is | expected verdict and findings |
|---|---|---|
| pipe_threads | nvtx_pipeline prefetch with KVIKIO_NTHREADS=8 | per-step stall (median) lower than pipe_prefetch's 47.9%; `diff pipe_prefetch pipe_threads` shows a shorter I/O phase; no single-thread saturation finding |
| pipe_small | prefetch, 4 KiB reads (below KvikIO's 16 KiB GDS threshold) | ACT; `posix_path_reads` (reads bypass GDS) and a large per-step stall (`pipeline_stall`) |
| vload_fst | vLLM 0.32 engine load of the 7B checkpoint, fastsafetensors with buffer registration (F2) | ACT with `buffer_registration`; most reads still staged through cuFile's buffer (as in W4) |
| vload_noreg | the same without registration | no `buffer_registration` problem; `diff vload_fst vload_noreg` shows a shorter I/O phase |
| vload_st | vLLM's default safetensors loader (no GDS) | no cuFile rule fires (no cuFile calls); verdict NO CHANGE or a copy finding, not a GDS finding |
| lmc_0x7 | LMCache MP server with a GDS L1 tier, stream flags 0x7, cuFile 1.13 (F4) | ACT with `async_blocking` for reads and writes in the LMCache server process |
| lmc_0xF | the same with 0xF | `async_blocking` for reads only, or none; a smaller share than lmc_0x7 (E38's W3 result: on cuFile 1.13, 0xF makes writes return early while reads still complete inside the call) |
| f5big | HDF5 2-D chunked read of 4 GiB into GPU memory (F5 at scale) | ACT with `small_copies` (host-to-device copies of one chunk row each) dominating, `host_staged` reads; also a speed test (report read and analyze time, memory) |

`w1_sec2` (HDF5's sec2 driver, no GDS) is recorded but not scored: there is no stated expectation for it.

## Fourth batch (written 2026-11-30 ~11:05 UTC, before these cases were recorded or analyzed)

Real applications from earlier survey cards that nanalyzer has never seen. Expectations come from the cards (FINDINGS.md
O2, C10, C12). The false alarms that would count against the tool are GDS route, staging, amplification or
registration problems that the cards contradict.

| case | what it is | expected verdict and findings |
|---|---|---|
| dali_gds | DALI 2.4 `fn.readers.numpy(device="gpu")`, 2,048 × 2 MiB `.npy` files, cold cache (O2) | reads direct (P2P), device bytes ≈ 1.0× requested, so no route or amplification problem. The drive is not busy for a fifth to a quarter of the read phase. Verdict: NO CHANGE with device busy ~75–80%, or ACT whose top finding is the per-batch setup DALI does between reads (handle registration, opens, header reads), which O2 measured as part of the gaps |
| ds_gds | DeepSpeed 0.20.2 ZeRO-3 NVMe parameter offload with GDS, 16 layers, 6 steps (C10) | the GPU waits on the device. A `pipeline_stall` (or `device_bound`) finding with the device as the main layer; registration (one 2 GB buffer, ~0.36 s at init) not a problem above the gate; no route problem |
| it_cufile | vLLM 0.32 load with InstantTensor's CUFILE backend (C12): one 1 GiB buffer registered once, 8 MiB reads on 32 threads | no `buffer_registration` problem above the gate; NO CHANGE with the drive busy most of the I/O phase |

## Fifth batch (written 2026-11-30 ~12:15 UTC, before these cases were recorded or analyzed): write paths and Zarr

From FINDINGS C9, O6 and C11. These test the write paths nanalyzer has barely seen.

| case | what it is | expected verdict and findings |
|---|---|---|
| makani_gds | Makani `RolloutBuffer` writing 2 × 6 slabs of 303 MB from GPU memory through HDF5's `gds` VFD (C9) | NO CHANGE: the writes run at the drive's write rate (~0.92 GB/s), with the device busy most of the write phase; no route or registration problem |
| fp_gds | DeepSpeed FastPersist GDS mode, `torch.save` of a 4 GiB GPU state dict (O6) | a copy finding: device-to-host and host-to-device copies of about the bytes written (the GPU → host → GPU round trip), taking a share of the write phase above the gate; the cuFile writes themselves direct |
| zarr_gdsstore | 1 GiB sharded uncompressed Zarr array read with KvikIO's GDSStore (C11) | the cuFile driver open inside the first read (~0.75 s) as setup inside the I/O phase, and the 4 MiB cuFile reads issued one at a time (no overlap); no route or amplification problem |
