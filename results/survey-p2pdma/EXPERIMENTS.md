# Overnight experiment log (2026-11-29 → 2026-11-30)

One entry per experiment, in the order run (exact times: file timestamps of the raw data on the node, UTC):
question, setup, command, raw-data path, result, and what it means for
`FINDINGS.md`. Times are UTC. Node: liqid07 (A100-PCIE-40GB, PM983 on `/mnt/nvme1`, driver 570.211.01 through E18 and 615.71.09 from E19, CUDA 12.8,
cuFile 1.13.1, PCI P2PDMA transport, stock `nvidia_uvm`). Nothing here has been sent upstream; patches live only
in this repository and on the node.

Shared paths: node scripts under `~/repro/survey/bin` (copies of `workloads/survey/`), node outputs under
`~/repro/survey/out`, copied to the subdirectory named in each entry.

## Index

| | Question | Outcome | Ledger |
|---|---|---|---|
| E1 | Why the GDS VFD labels host copies device-to-device | HMM: `is_device_pointer()` calls all host memory device memory; harmless for H2D, 4.6× slower for host destinations | F5 |
| E2 | Where C9's 7,595 cuFile errors came from | SGLang GDS_MT run (C8), not Makani; C9 corrected | C8, C9 |
| E3 | Fix F5 with a strided copy request (HDF5 + VFD) | 4 GiB 256² read into GPU 61.1 → 2.1 s | F5 |
| E4 | Which cuFile config DeepSpeed's GDS handle gets | literal `$PWD` path: own settings never applied, user's replaced; compat mode on P2PDMA-only host | F6 |
| E5 | ZeRO-3 NVMe offload, aio vs GDS | GDS 5% faster per step | C10 |
| E6 | F5 on writes | same defect; 256 MiB write 4.40 → 0.29 s with E3's patch | F5 |
| E7 | Where a ZeRO-3 step goes (trace) | ~80% drive-bound; write-back is libaio, not GDS | C10 |
| E8 | Does E4 cost step time | no (compat ≈ P2PDMA on one drive) | F6 |
| E9 | Zarr v3 GPU read paths | no F5-like defect; zarr-kvikio fastest; a false lead explained | C11 |
| E10 | cuFile open cost per transport | 0.65 s P2PDMA vs 0.40 s nvidia-fs | O5 |
| E11 | F5 with 3-D chunks | worse (30 s / GiB); E3 patch covers it (1.2 s) | F5 |
| E12 | vLLM InstantTensor vs fastsafetensors | InstantTensor CUFILE fastest on P2PDMA (5.9 s); registers one buffer | C12, F2 |
| E13 | cudaMemcpy probes in the tracer | F5 seen end to end in one GDSight trace | F5 |
| E14 | Freshness / prior reports | all unfixed upstream; F5 cites vfd-gds #11 | F2, F4, F5, F6 |
| E15 | DeepSpeed FastPersist aio vs GDS | GDS mode 16% slower (GPU → host → GPU) | O6 |
| E16 | VFD-only `read_selection` (cache off) | 4 GiB 256² 514 → 5.2 s on stock HDF5 | F5 |
| E17 | ... with concurrent chunk reads | 514 → 1.54 s; every layout at drive rate, 2–2.8× faster than host path | F5 |
| E18 | VFD-only `write_selection` (cache off) | 256 MiB write 16.2 → 0.60 s; not faster than buffered host writes | F5 |
| E19 | F4 on driver 615 and cuFile 1.15–1.20 (microbenchmark) | unchanged through 1.19; 1.20 makes `0x7` reads return early, writes still block | F4 |
| E20 | F4 end to end (LMCache) on driver 615 | cuFile 1.13: 13.4–14.2 s (unchanged); 1.20: 5.5 s (`0xF`: 5.0 s) | F4 |
| E21 | F2, C6, O5 on driver 615 / cuFile 1.20 | F2 unchanged (4 GiB 0.74 s; vLLM 8.0 s); C6 penalty gone from 1.17; O5 gap remains | F2, C6, O5 |
| E22 | GDSight on driver 615 + cuFile 1.20 | works without a rebuild; shows `0x7` writes still issued inside the call | F4 |
| E23 | E19–E21 on driver 620 + kernel 6.8.0-1068 | all unchanged (F2, F4, C6, O5) | F2, F4, C6, O5 |
| E24 | gds-diag on driver 620, CUDA 12.8 vs 13.5 view | runtime-check right in both; stock mount-check misreads P2PDMA (cuFile ≤1.15) and fails a working route (1.16+) | D1 |
| E25 | vLLM 0.34 (CUDA 13) loaders on driver 620 | F2 holds (7.7 vs 5.6 s); PyTorch cu130 bundles cuFile 1.15.1 | F2, C12, F4 |
| E26a | nvidia-fs fails to load after each kernel upgrade | its DKMS build takes symbol CRCs from the running kernel; one-token Makefile fix | N1 |
| E26 | Re-checks on driver 620 + kernel 7.0 | F4, C6, O5 unchanged; F2 worse: register 4 GiB 0.88 s, fastsafetensors 31% slower than no GDS | F2 |
| E27 | gds-diag on kernel 7.0 | runtime-check --kernel-trace calls direct runs host-staged (marker function gone); fixed in fork, 8/8 after | T1, D1 |
| E28 | vLLM 0.34 on kernel 7.0 | fastsafetensors 8.3 s vs 6.6 s without GDS; InstantTensor 5.9 s | F2, C12 |
| E29 | F3 on kernel 7.0 | GDSight would not load (verifier E2BIG, missing kprobe); fixed in fork; F3 holds: 0.30 vs 2.5–2.7 GiB/s | F3, T1 |
| E30 | Why registration is slower on 7.0 | same per-page loop, ~20% more CPU per page (extra insert_page/set_ptes) | F2 |
| E31 | GDSight trace of LMCache on kernel 7.0, cuFile 1.13 vs 1.20 | one cuFile I/O thread issues all I/O; 1.20 removes the 70 ms store tail; the remaining 10% gap is 8% less KV retrieved | F4 |
| E32 | Head-to-head: same runs under iostat, cuFile stats, strace, Nsight Systems 2026.5.2 (5 configs), runtime-check, GDSight | Nsight at full strength shows every mechanism and, with SQL, the same per-class device numbers; GDSight adds integration, not visibility | H1, C3, F4, F5 |
| E33 | Nsight follow-ups: NVTX arguments, hand-made kprobe/uprobe, CPU sampling of a registration | cuFile ranges carry no arguments; Nsight records tracefs kprobes/uprobes with arguments; its sampling missed F2's kernel loop (7 samples in 0.89 s) | H1, F2 |
| E34 | Attach to an already-running GDS service | Nsight (system-wide) records 0 cuFile/KvikIO/CUDA calls of it; GDSight records 3,480 cuFileRead + P2P + NVMe | H1 |
| E35 | Cold analysts: Nsight+skill pack vs GDSight+gds-diag on F5 and C3 | all four correct with measured fixes in 6–11 min; GDSight deeper on route/device/arguments, Nsight on sampling/latency | H1 |
| E36 | Screening: 5 blinded workloads (4 known problems + 1 healthy control), no symptom given, Nsight+skill pack vs GDSight+gds-diag | core 18/19 vs 19/19, bonus 0/5 vs 3/5; errors 0 vs 2; both found true problems outside the key; W4 registration barely used (13.1 of 14.2 GiB staged) | H1, F2 |
| E37 | Trace corpus before the lease ends: 23 cases × untraced / Nsight / GDSight / both-in-one-run | 9.5 GB, copied here and to the lab server; W3 re-captured (two libcufile copies); vLLM needs `--trace-fork-before-exec` | nanalyzer |
| E38 | nanalyzer (C++ analyzer over Nsight + GDSight) on E36 and held-out E37 cases | E36 19/19 core in each mode (development set), bonus 1/2/3, no false alarms; held-out (5 batches incl. real apps and write paths): 24 met, 7 partly, 8 not met (2 where the expectation was wrong), 6 capture gaps answered INCONCLUSIVE; F4 refined (0xF: writes return early, reads do not; LMCache's writes still block) | F4, H1 |
| E39 | 48 fresh agents optimize two GPU I/O tasks (KvikIO loader, HDF5 GDS-VFD reader) with Nsight, GDSight+gds-diag, both, or both + GIOmeter; 3 reps; rerun (E39b) after extending GDSight's capture to the libc vector and stdio calls | all arms reach the drive's rate (KvikIO ~10x, HDF5 ~41x) in 10-26 min; no arm faster or better beyond rep spread; GIOmeter agents had an explicit stop signal and route evidence the Nsight arm lacked; capture extension made POSIX-only variants visible to op_table and GIOmeter | GIOmeter, H1 |

Node state after E18 (E19 onward: see "Driver upgrade" below): GPU idle, stock `nvidia_uvm`, LMCache flags `0x7`, `/etc/cufile.json` unchanged,
`/var/lib/gdsight/libcufile-wheel.so` → survey-venv, `/var/lib/gdsight/libcudart.so` → CUDA 12.8 (new link, for the
cudart tracer prefixes). New on the node: `libaio-dev`, venvs `~/ds-venv`, `~/zarr-venv`, `~/ds-fix` (patched
DeepSpeed copy), `instanttensor` in `~/vllm-venv`, HDF5/VFD variants `~/hdf5-2.3-m2d`, `~/vfd-gds-{m2d,ptr,sel,selmt,selw}`,
tracer prefixes `~/dc-prefix-{pcidma,wheel}cudart`; test data under `/mnt/nvme1/gdsight-survey/{h5_3d,h5w,zarr,ds}`.

---

## E1. Why does the GDS VFD label host-to-GPU copies `cudaMemcpyDeviceToDevice` (F5)?

**Question.** F5's bpftrace counts showed every per-row `cudaMemcpy` with kind 3 (D2D) although the source is the
host-side chunk-cache buffer. Is `is_device_pointer()` wrong, and does the wrong kind cost time?

**Setup.** `workloads/survey/ptr_kind.cu` (pointer attributes of malloc / cudaMallocHost / cudaMalloc / static
memory; 65,536 × 1 KiB host→device copies per kind), `workloads/survey/h2h_kind.cu` (host→host copies per kind vs
`memcpy`). `nvidia-smi -q`: Addressing Mode HMM.

**Result** (`legate/e1_ptr_kind.jsonl`).
- `cudaDevAttrPageableMemoryAccess = 1` (HMM). For `malloc` and static memory `cudaPointerGetAttributes` returns
  `type = cudaMemoryTypeUnregistered` but a **non-NULL `devicePointer`**. hpc-io vfd-gds 1.0.3 `is_device_pointer()`
  tests `devicePointer != NULL`, so under HMM it calls every host pointer device memory: H2D, D2H and H2H copies are
  all issued as D2D.
- The kind does not change the cost: 1 KiB pageable→device 14.1 µs (H2D) / 13.9 (D2D) / 13.9 (Default); pinned
  14.5 µs for all three. Data verified.
- Host→host 1 KiB: `cudaMemcpy` 2.4–2.5 µs for any kind, `memcpy` 0.09 µs (26×). 4 MiB: cudaMemcpy 0.20 ms,
  memcpy 0.36 ms (first touch).

**Consequence for F5.** The misclassification is real but harmless for speed on this path; the cost is the number of
synchronous CUDA calls. It does matter for host destinations: reading the 256 MiB 2-D chunked file into *host*
memory through the GDS VFD (`h5_gpu_read ... gdshost`, new mode) takes 1.16 s vs 0.25 s with the default driver
(row-chunked file: 0.27 vs 0.24 s), because each chunk row becomes a 2.4 µs `cudaMemcpy` instead of a `memcpy`
(`legate/e1_gdshost.jsonl`).

## E2. Where did C9's 7,595 "already registered" cuFile errors come from?

**Question.** C9 listed 7,595 `cuFileBufRegister error device pointer already registered` lines as an unexplained
event of the first Makani GDS run.

**Method.** Read `~/repro/survey/cufile.log` (cuFile writes it into the working directory) and matched timestamps
and PIDs against the run logs in `~/repro/survey/out`.

**Result.** All 7,595 lines carry 29-11-2026 04:31:03 UTC, PID 277817 / TID 278254. That is the SGLang HiCache run
`sgl_drop_GDS_MT` (log written 04:30–04:31, same TID 278254 in its 5,820 "GDS_MT: warning: buffer registration failed -
will use compat mode: error=5023" lines; cuFile 1.13 `cufile.h`: 5023 = `CUFILEOP_BASE_ERR + 23`). The Makani venv was built at 04:57. Error 5023 is
`CU_FILE_MEMORY_ALREADY_REGISTERED`: HiCache registers its host pool, then GDS_MT registers each page buffer inside
it again per file. **Consequence:** C9's "unexplained event" was a misattribution and is removed; C8 gains the reason
its ~7,800 per-file registrations are wasted. Lesson for the method: cuFile's log is per working directory, not per
run; trace_cmd.sh should give each run its own `logging.dir`.

## E3. F5 prototype: a strided memory-copy request between HDF5 and the GDS VFD

**Question.** Can F5 be fixed rather than avoided by choosing full-width chunks, and where does the fix belong?

**Change** (local only; `workloads/survey/patch_h5_memcopy2d.py`, diffs in `workloads/survey/patches/`, build
script `workloads/survey/61-h5-m2d.sh`):
- HDF5 2.3.0 (`H5Dcompact.c`, `H5FDpublic.h`): if the driver sets a new feature bit `H5FD_FEAT_MEMMANAGE_2D`,
  `H5D__compact_readvv/_writevv` merge consecutive copy sequences with equal length and constant source and
  destination strides into one `H5FD_ctl(H5FD_CTL_MEM_COPY_2D)` (experimental opcode `H5FD_CTL_OPC_EXPER_MIN + 7`)
  instead of one `H5FD_CTL_MEM_COPY` per sequence. Drivers without the bit see no change.
- hpc-io vfd-gds 1.0.3 (`H5FDgds.c`): sets the bit; serves the request with one `cudaMemcpy2D` (host-to-host: a
  `memcpy` loop); `is_device_pointer()` classifies by `cudaPointerAttributes.type`; host-to-host `MEM_COPY` uses
  `memcpy`.
- Variants: `h523` stock, `ptr` (VFD pointer/memcpy fix only, stock HDF5), `m2d` (both).

**Runs.** `workloads/survey/h5_m2d_runs.sh`: one `H5Dread` of the whole dataset, cold page cache, 3 repetitions,
default chunk cache, every element verified (`H5R_FULLCHECK=1`), 126 runs, 0 failures. Raw:
`legate/e3_h5_m2d_runs.jsonl`; table: `legate/e3_h5_m2d_summary.md` (`tools/h5_ab_summary.py`).

| 4 GiB float32 (32768²), median of 3 | stock → GPU | m2d → GPU | stock → host (gds VFD) | ptr → host | m2d → host | default driver → host |
|---|---|---|---|---|---|---|
| 256 × 256 chunks | 61.06 s | **2.12 s** | 18.80 s | 5.04 s | 3.94 s | 3.90 s |
| 1024 × 1024 chunks | 17.65 s | **1.94 s** | 8.17 s | 4.45 s | 3.89 s | 3.89 s |
| 16 × 32768 (full-width) | 1.84 s | 1.83 s | 3.94 s | 3.62 s | 3.61 s | 3.59 s |
| contiguous | 1.36 s | 1.36 s | 3.28 s | 3.28 s | 3.25 s | 3.25 s |

256 MiB file (8192², 256 × 256 chunks): stock → GPU 3.15 s, m2d 0.17 s; host: 1.22 → 0.27 s (default driver 0.26 s).

**Result.** With the strided request a 2-D chunked read into GPU memory runs at 2.0–2.2 GB/s, 29× (256²) and 9×
(1024²) faster than stock and ~1.9× faster than the default driver reading into host memory; full-width and
contiguous layouts are unchanged (no regression). The pointer fix alone does nothing for GPU destinations (the copy
kind does not matter, E1) but fixes most of the host-destination slowdown (18.8 → 5.0 s). Remaining gap of m2d →
GPU (2.1 s) vs contiguous (1.36 s): the chunk cache's host bounce (cuFileRead of each chunk into host memory, then
one H2D copy per chunk); not pursued. Noise: the small row-chunked file's GPU reads are bimodal (0.13 / 0.23 s) in
every variant. Not covered: the chunk-cache-off path (still one 1 KiB driver read per row), 3-D chunks (the
patch merges rows within a plane; each plane would be one request), writes (E6).

## E4. DeepSpeed DeepNVMe: which cuFile configuration does its GDS handle get?

**Question.** DeepSpeed 0.20.2 (released 2026-11-28; same code on master) `deepspeed_py_gds_handle.cpp` writes
`local_cufile.json` (queue depth, `max_io_threads` = `max_request_parallelism` = intra-op parallelism, parallel I/O)
into the working directory and then calls `putenv("CUFILE_ENV_PATH_JSON=$PWD/local_cufile.json")`. `putenv` does not
expand `$PWD`. What does cuFile do with that, and with a user's own `CUFILE_ENV_PATH_JSON`?

**Method.** `workloads/survey/cufile_env_probe.c` (driver properties incl. the P2PDMA status bit, thread count, a
1 GiB `cuFileRead` into a registered GPU buffer, nvidia-fs read-counter delta) under four settings; then
`workloads/survey/ds_gds.py` (DeepNVMe `gds_handle`: pin two 1 GiB device tensors, `async_pwrite`, `async_pread`,
verify) with and without a user config. Finally both inside a private mount namespace (`unshare -m`) where
`/etc/cufile.json` is bind-mounted with `use_pci_p2pdma: false` (the shipped default) and, in the last step,
nvidia-fs is hidden (`/proc/driver/nvidia-fs` and `/dev/nvidia-fs*` covered), as on a P2PDMA-only host. The system
file was not modified. Raw: `deepspeed/e4_*`.

**Result.**
- A literal `$PWD/local_cufile.json` is silently ignored: cuFile falls back to `/etc/cufile.json` with nothing at
  log level ERROR (same properties and 8 threads as unset; the absolute path gives 12 threads, i.e. DeepSpeed's 8
  I/O threads instead of the system's 4). DeepSpeed's own cuFile settings are never applied.
- The `putenv` also replaces any `CUFILE_ENV_PATH_JSON` the user set. In DeepSpeed with `CUFILE_ENV_PATH_JSON =
  cfg/nvfs.json` (nvidia-fs transport): the process ends with `$PWD/local_cufile.json` and the I/O goes over P2PDMA
  (nvidia-fs counters 0) — the user's choice is lost.
- Stock system config + user config enabling P2PDMA: a plain cuFile process uses P2PDMA (nvidia-fs counter 0);
  DeepSpeed's handle uses nvidia-fs (counters move; pinning 2 GiB takes 0.01 s, the nvidia-fs cost, vs 0.37 s on
  P2PDMA, cf. O1).
- Same with nvidia-fs hidden: the plain process logs `cuFile using (NVME P2PDMA)`; DeepSpeed's logs `running in
  compatible mode`, i.e. its "GDS" handle does POSIX I/O through host bounce buffers. Data correct in every case;
  reads drive-bound at 3.1 GB/s on this one drive either way, so the cost here is CPU and copies, not throughput.
- For scale, GPU tensors through DeepNVMe's `aio_handle` (CPU bounce): 1.04–1.06 GB/s read, 0.74–0.76 GB/s write,
  vs `gds_handle` 3.09–3.11 / 0.96–0.99 GB/s (same 1 MiB blocks, QD 32, 8 threads).

**Search for prior reports** (2026-11-29): no DeepSpeed issue or PR mentions `local_cufile.json` or
`CUFILE_ENV_PATH_JSON`; the code carries a TODO about the file location and multi-rank use, not about expansion.

## E5. DeepSpeed ZeRO-3 with parameters offloaded to NVMe: aio vs GDS

**Question.** In DeepSpeed's production GDS path (ZeRO-Infinity parameter swapping, `aio.use_gds`), what does GDS
buy on P2PDMA, and does E4 matter there?

**Setup.** `workloads/survey/ds_zero_offload.py` + `ds_zero_runs.sh`: 16 bf16 `Linear(8192, 8192)` layers (1.07 B
parameters, 2.1 GB), batch 8 × 512 × 8192, ZeRO-3, `offload_param` to NVMe (10 buffers of 100 M elements),
`offload_optimizer` to CPU (DeepSpeed's optimizer swapper has no GDS path), AdamW; `aio`: 1 MiB blocks, QD 32,
8 threads; 6 steps per run, 3 runs per arm, cold cache. DeepSpeed 0.20.2, PyTorch 2.11 cu128 (`~/ds-venv`).
Raw: `deepspeed/e5_ds_zero.jsonl` (+ per-run logs on the node).

**Result.**

| ZeRO-3 NVMe param offload, P2PDMA | init | first step | steady step (median, min–max of 15) | peak GPU |
|---|---|---|---|---|
| aio (CPU bounce) | 17.7–17.9 s | 4.89–4.95 s | 3.81 s (3.71–3.95) | 4.76 GiB |
| GDS | 20.3–20.4 s | 4.22–4.49 s | 3.61 s (3.55–3.75) | 5.59 GiB |

GDS is ~5% faster per step and costs +2.5 s at start (pinning the 2 GB GPU swap buffer; P2PDMA registration, O1/F2)
and +0.8 GiB of GPU memory (swap buffers on the GPU instead of in pinned host memory). Every GDS run ended with
`CUFILE_ENV_PATH_JSON=$PWD/local_cufile.json` (E4): DeepSpeed's own cuFile settings were not in effect; the system
config carried P2PDMA. Where the step time goes is E7.

## E6. F5 on the write side: H5Dwrite of a 2-D chunked dataset from GPU memory

**Question.** `H5D__compact_writevv` uses the same per-sequence `H5FD_CTL_MEM_COPY`; are writes affected, and does
the E3 patch fix them?

**Setup.** `workloads/survey/h5_gpu_write.c` (create file + dataset with early allocation, one `H5Dwrite` of a
256 MiB 8192² float32 array, `H5Fclose` + `fsync`, then read back with the default driver and compare every
element) and `h5_write_runs.sh`: chunks 256², 1024², 64 × 8192 (full width), contiguous; stock (`h523`) vs
patched (`m2d`); source GPU (`gds`), host through the GDS VFD (`gdshost`), host with the default driver (`sec2`);
3 reps, cold cache. 60 runs, 0 failures, all verified. Raw: `legate/e6_h5_write.jsonl`.

| 256 MiB, median of 3 | H5Dwrite: stock → GPU src | patched | stock, host src via GDS VFD | patched | default driver |
|---|---|---|---|---|---|
| 256 × 256 chunks | 4.404 s | **0.287 s** | 1.177 s | 0.090 s | 0.082 s |
| 1024 × 1024 chunks | 1.120 s | 0.191 s | 0.377 s | 0.076 s | 0.077 s |
| 64 × 8192 (full width) | 0.189 s | 0.187 s | 0.085 s | 0.072 s | 0.070 s |
| contiguous | 0.285 s | 0.284 s | 0.184 s | 0.185 s | 0.187 s |

**Result.** Writes have the same defect (256² chunks: 15× slower from GPU memory than after the patch; 1024²: 6×)
and the same patch fixes them, with no change for full-width and contiguous layouts. Side observation: with the
GDS VFD, `H5Fcreate` + `H5Dcreate` take 0.68–1.47 s against 0.01–0.19 s with the default driver (cuFile driver
open and, for chunked early allocation, the GDS path's allocation writes); not investigated.

## E7. Where a ZeRO-3 NVMe-offload step goes, with GDS (GDSight trace)

**Setup.** One E5 GDS run (4 steps) under the wheel tracer (`~/dc-prefix-wheel`, `/var/lib/gdsight/libcufile-wheel.so`
pointed at ds-venv's `nvidia-cufile-cu12` 1.13.1.3 for the run, restored after). As O4 predicts, DeepSpeed's
`gds.so` links the toolkit libcufile but the process uses PyTorch's wheel copy (`/proc/self/maps`). 697,440 events,
0 lost; traced steps 4.51 / 3.57 / 3.62 / 3.57 s (untraced 3.55–3.75); init 35.7 s vs 20.3 s untraced (uprobe cost
on registration, F3). Trace: `deepspeed/e7_ds_zero_gds.pfw.gz`; tools: `tools/trace_summary.py`,
`tools/nvme_window.py` (new).

**What the trace shows.**
- One `cuFileBufRegister` of the 2 GB swap buffer (0.36 s, 183 ms/GiB: the P2PDMA cost of F2).
- Swap-in is GDS: 136 `cuFileRead`s of exactly 128 MiB (one parameter partition each, 16 per pass), each split by
  cuFile into four 32 MiB `pread64`s on its worker threads with P2PDMA mappings (15,936 `pci_p2pdma_map_segment`).
- Only 16 `cuFileWrite`s (128 MiB each), all during initialization (the first swap-out). In every training step
  the device still writes ~2 GiB (block-layer write commands at the end of each step), but not through cuFile: after
  the CPU-offloaded optimizer step the updated bf16 parameters are host tensors, and DeepSpeed's handle sends
  non-CUDA tensors to its libaio path (`_create_io_op_desc`: `buffer.is_cuda()` → GDS, else aio), which GDSight
  does not probe. (Checked because "no cuFileWrite after init" looked like parameters not being written back; they
  are.)
- Window 38.5–56 s (the steady steps): 15.0 GiB device reads, 8.0 GiB writes; at this drive's rates (3.1 / 0.97
  GB/s) that is 14.1 s of the 17.5 s. The step is ~80% drive-bound and ~half of it is the write-back, which GDS
  does not carry here. Hence the 5% of E5.

**Consequence.** Confirmation-type result (C10): with ZeRO-3 + CPU optimizer, DeepSpeed's GDS covers parameter
swap-in only; the ceiling for GDS on this setup is the read share of the step. Not a defect.

## E8. Does E4 cost anything in a real run? ZeRO-3 on a simulated P2PDMA-only host

**Setup.** Mount namespace as in E4 (shipped `/etc/cufile.json` with P2PDMA off, nvidia-fs hidden), user enables
P2PDMA with `CUFILE_ENV_PATH_JSON=user_p2p.json`; E5's ZeRO-3 workload with GDS, 6 steps, 2 reps per arm.
`stock` = DeepSpeed 0.20.2; `fixed` = a copy of the package (`~/ds-fix`, `PYTHONPATH`, own
`TORCH_EXTENSIONS_DIR`) with `workloads/survey/patch_ds_cufile_env.py` applied (keep a user's
`CUFILE_ENV_PATH_JSON`, else set the generated file's absolute path; diff in
`workloads/survey/patches/deepspeed-0.20.2-cufile-env.diff`). cuFile mode from each run's cuFile log.
Script `workloads/survey/ds_ns_runs.sh`; raw `deepspeed/e8_ds_ns.jsonl`.

| ZeRO-3 GDS, P2PDMA-only host, user config | cuFile mode (log) | steady step, median (min–max) |
|---|---|---|
| stock r1 / r2 | `running in compatible mode` | 3.547 (3.47–3.56) / 3.562 (3.55–3.60) s |
| fixed r1 / r2 | `cuFile using (NVME P2PDMA)` | 3.704 (3.62–3.83) / 3.982 (3.93–4.06) s |

(fixed r1's init of 40 s includes JIT-building the other DeepSpeed ops in the new extensions directory.)

**Result.** The fix does what it should (the user's config is kept and P2PDMA is used), but on this one drive the
compat-mode run is not slower; if anything P2PDMA is 4–12% slower here, within the run-to-run spread seen in E5.
The step is drive-bound (E7), and compat mode's host bounce costs CPU but no step time. **Consequence:** E4 is a
real, silent configuration defect (DeepSpeed never applies its own cuFile settings and discards the user's), but
no performance cost was shown on this node. It belongs in the ledger as a low-impact defect, not a performance
finding; on storage fast enough to make the bounce copy the limit, the outcome could differ (not tested).

## E9. Zarr v3 into GPU memory: zarr's GPU buffers, KvikIO GDSStore, scverse zarr-kvikio

**Question.** Zarr is the other chunked-array format GPU users read (climate, imaging). Does any of its GPU read
paths show an F5-like per-chunk or per-row cost on P2PDMA?

**Setup.** `~/zarr-venv`: zarr 3.4.2, kvikio-cu12 26.10.0, zarr-kvikio 0.1.0 (scverse; nvCOMP 6.0), cupy 14.2,
wheel cuFile 1.14.1.1. `workloads/survey/zarr_gpu_read.py` makes 1 GiB float32 16384² arrays with 256² chunks:
plain (4,096 chunk files) or sharded 4096² (16 shard files), uncompressed or zstd level 1; reads the whole array
(`z[:]`) with `host` (numpy), `zarrgpu` (`zarr.config.enable_gpu()`, LocalStore), `gdsstore`
(`enable_gpu()` + `kvikio.zarr.GDSStore`), `zk` (`zarr_kvikio.enable()`); every element checked on the device.
`workloads/survey/zarr_runs.sh`, cold page cache, 3 reps. Raw: `zarr/e9_zarr_warm.jsonl` (with a 64 MiB warm-up
read first) and the node's `e9_zarr.jsonl` (without).

| 1 GiB, median of 3, warm process, cold cache | host (numpy) | zarrgpu | GDSStore | zarr-kvikio |
|---|---|---|---|---|
| 256² chunks, uncompressed | 1.30 s | 2.14 s | 1.70 s | **1.02 s** |
| 256² chunks, sharded 4096², uncompressed | 1.01 s | 1.35 s | 0.59 s | **0.54 s** |
| 256² chunks, zstd | 2.03 s | 3.70 s | 3.28 s | **1.08 s** |
| 256² chunks, sharded, zstd | 1.69 s | 2.65 s | 2.43 s | **0.52 s** |

**A false lead, recorded.** Without a warm-up, zarr-kvikio looked 1.9× slower than GDSStore on the sharded
uncompressed array (1.28 vs 0.67 s). GDSight traces of both (`zarr/e9_trace_s4096_none_{zk,gdsstore}.pfw.gz`):
identical I/O (256 `cuFileRead`s of 4 MiB, each four 1 MiB P2PDMA `pread64`s), zarr-kvikio's 8-wide and done in
0.56 s vs GDSStore's serial 0.66 s; the difference was one 0.75 s `cuFileHandleRegister` (cuFile driver
initialization) that zarr-kvikio pays inside its first GPU read and GDSStore when the store is opened. A 1-element
warm-up did not move it (zarr-kvikio reads requests below `kvikio.min_bytes` on the CPU, without cuFile); a 64 MiB
one did. Also seen: one 216 ms window mid-read in zarr-kvikio with the drive idle and no syscalls of note (GPU-side
copy or Python between two fetch batches; not visible to GDSight).

**Result.** No F5-like defect: Zarr's GPU paths read whole chunks (or shard ranges) and scatter on the GPU.
zarr-kvikio is the fastest GPU path in every layout (sharded: ~2.0 GB/s, ~65% of the drive) and 2× faster than the
host path; KvikIO's own GDSStore is slower than reading to host for unsharded and compressed arrays (per-chunk
serial reads, CPU decode). Confirmation (C11); the one-time cuFile open is E10.

## E10. cuFile driver open: 0.65 s on P2PDMA vs 0.40 s on nvidia-fs

**Setup.** `workloads/survey/cufile_open_time.c` (CUDA context first, then time `cuFileDriverOpen` and the first
`cuFileHandleRegister`), 3 runs per transport; `strace -f -c` of one run each. Raw: `zarr/e10_*`.

**Result.** `cuFileDriverOpen` 0.647–0.661 s with P2PDMA, 0.403–0.407 s with nvidia-fs (first handle 10 ms either
way). The P2PDMA open makes 1,590 `ioctl`s (0.94 s summed over threads) vs 1,037 (0.72 s) and 295 vs 221 `mmap`s,
consistent with cuFile mapping its bounce-buffer pool through the UVM P2P path (the per-page mapping of F2, at
open). Libraries that open cuFile lazily (zarr-kvikio on the first large GPU read, the HDF5 GDS VFD at
`H5Fcreate`/`H5Fopen`, E6) put this on the first operation. Not tested with the batched UVM module (swapping it
needs the user's approval again). Observation O5.

## E11. F5 with 3-D chunks (time × lat × lon layouts)

**Setup.** `workloads/survey/h5_make3d.py` (h5py, `~/makani-venv`) writes 1 GiB float32 datasets of shape
(64, 2048, 2048) with chunks (1, 256, 256), (8, 128, 128) and (1, 2048, 2048) (one full plane per chunk);
`h5_gpu_read.c` now reads 1-, 2- or 3-D datasets. `workloads/survey/h5_3d_runs.sh`: stock vs patched (E3) into GPU
memory and into host memory through the GDS VFD, default driver baseline, 3 reps, cold cache, all elements verified
(45 runs, 0 failures). Raw `legate/e11_h5_3d.jsonl`, table `legate/e11_h5_3d_summary.md`.

| 1 GiB, median of 3 | stock → GPU | patched → GPU | stock → host (GDS VFD) | patched → host | default driver → host |
|---|---|---|---|---|---|
| (1, 256, 256) | 15.75 s | **0.55 s** | 4.73 s | 0.98 s | 0.95 s |
| (8, 128, 128) | 30.32 s | **1.20 s** (0.76–1.23) | 10.78 s | 0.99 s | 1.03 s |
| (1, 2048, 2048) | 0.40 s | 0.40 s | 0.85 s | 0.84 s | 0.85 s |

**Result.** The defect is worse in 3-D (8 × 128 × 128 chunks: one 512 B copy per chunk row, 2 M copies, 30 s for
1 GiB) and the E3 patch covers it without a 3-D descriptor: each chunk plane becomes one strided request (8 per
chunk), 25–28× faster, and 1.7× faster than the host baseline for (1, 256, 256). The (8, 128, 128) patched reads
are bimodal (0.76 / 1.20 / 1.23 s); with 8 requests per chunk a 3-D descriptor would remove the rest. Full-plane
chunks are unaffected.

## E12. vLLM weight loading with InstantTensor (GDS and non-GDS backends) vs fastsafetensors (F2)

**Question.** ModelExpress's loading chain prefers InstantTensor (`instanttensor` 0.2.3, vLLM
`--load-format instanttensor`, `INSTANTTENSOR_BACKEND` = CUFILE / URING / AIO / MMAP) for local safetensors. How do
its backends compare on P2PDMA, and does its GDS backend pay F2's registration cost?

**Setup.** `~/vllm-venv` (vLLM 0.32.0+cu129, torch 2.13, wheel cuFile 1.14.1.1) + `pip install --no-deps
instanttensor==0.2.3`. 7B checkpoint (`ckpt7b`, 15.2 GB, 4 files), `workloads/survey/vllm_load.py`, sweep
`workloads/survey/vllm_it_sweep.sh`, cold cache, 3 reps; P2PDMA (`cfg/base.json`) and nvidia-fs (`cfg/nvfs.json`)
for the two cuFile arms. Raw `vllm/e12_vllm_it.jsonl`; traces `vllm/e12_trace_{it_cufile,fst}.pfw.gz` (wheel
tracer pointed at vllm-venv's libcufile for the runs, restored after).

| vLLM 0.32, 7B, "Loading weights took" (3 runs) | P2PDMA | nvidia-fs |
|---|---|---|
| InstantTensor CUFILE | **5.89–5.94 s** | 5.38–5.39 s |
| fastsafetensors (F2) | 7.91–7.92 s | 5.43–5.44 s |
| vLLM default (safetensors, mmap) | 7.43–7.46 s | |
| InstantTensor URING (its default) | 7.28–7.44 s | |
| InstantTensor AIO | 7.17–7.24 s | |
| InstantTensor MMAP | 6.66 s | |

**What GDSight shows.** InstantTensor CUFILE: one `cuFileBufRegister` of a 1.02 GiB staging buffer (0.20 s,
195 ms/GiB — F2's per-page cost, paid once), 1,824 `cuFileRead`s of 8 MiB on 32 threads, each split into 1 MiB
P2PDMA reads, then a device-side copy into owned tensors (`copy=True` in vLLM's iterator). fastsafetensors: four
`cuFileBufRegister`s covering 14.2 GiB (each file's buffer; 2.65 s under the tracer, ~187 ms/GiB), 910 reads of
16 MiB on 16 threads.

**Result.** On P2PDMA, InstantTensor's GDS backend is the fastest loader here (25% faster than fastsafetensors and
than vLLM's default) and pays only 0.5 s more than on nvidia-fs, against 2.5 s for fastsafetensors: registering a
fixed staging buffer once keeps F2's cost constant instead of proportional to model size, at the price of a D2D copy.
This is the fix direction F2 proposes, already shipping in another loader. InstantTensor's own guidance ("Prefer
URING > AIO > CUFILE … CUFILE … high throughput can be offset by cuFile initialization overhead") is wrong for this
node: its default (URING) is 25% slower than CUFILE, and cuFile's open (O5) is outside the measured weight-load
time but inside engine start-up, which is still 1.4 s faster with CUFILE (28.5 vs 30.1 s). Confirmation (C12) and
support for F2.

## E13. GDSight probes for CUDA runtime copies; F5 seen end to end in one trace

**Change** (tracer, user's fork only: izzet/datacrumbs branch `feat/cudart-probes`, commit 9cf9f5a, pushed, no PR;
the GDSight submodule pin is unchanged). The cuFile plugin gains opt-in uprobes (`GDSIGHT_CUDART_PROBES`) on
`cudaMemcpy`, `cudaMemcpy2D` and `cudaMemcpyAsync` in `/var/lib/gdsight/libcudart.so` (a link to the process's
libcudart), recording bytes, copy kind, rows (2-D) and destination. New host configs
`izzet-gdstrace-node-pcidmacudart` / `-wheelcudart`; node build `~/dc-prefix-pcidmacudart`
(`chameleon/build_datacrumbs.sh` with `PREFIX`, `HOSTCFG`, `BUILD=build-pcidmacudart`, `SKIP_DFA=1`), link
pointed at the CUDA 12.8 libcudart.

**Validation.** `h5_gpu_read` of the 256 MiB 256²-chunked file, stock and patched (E3), traced
(`legate/e13_h5_{h523,m2d}.pfw.gz`; 313,992 and 52,960 events, 0 lost):
- stock: 1,024 `cuFileRead`s of 256 KiB (each one `pread` into the host chunk buffer), then 262,144 `cudaMemcpy`s of
  exactly 1,024 B with kind 3, 2,636 ms inside them (read 3.77 s traced vs 3.15–3.74 untraced);
- patched: the same reads, then 1,024 `cudaMemcpy2D`s of 262,144 B in 256 rows, kind 4 (default), 116 ms (read
  0.25 s traced).
The three 4-byte D2H copies in both are the reader's own spot checks. Counts match the bpftrace counts of F5.

**Consequence.** F5's "needs GDSight" check moves from partial to ✓: one GDSight trace now shows the file reads,
where they land, and the per-row copies that dominate.

## E14. Freshness and prior-report check of the strong findings against upstream (2026-11-29)

- F4 (LMCache): `_STREAM_REGISTER_FLAGS = 0x7` still on LMCache main in `cufile.py` and `hipfile.py` (`mufile.py`
  uses `0x1`); latest release v0.5.9rc2 (2026-11-28). No issue mentions `cuFileStreamRegister` or the flags.
- F5 (HDF5 + vfd-gds): hpc-io/vfd-gds master (last commit 2026-03-25) still tests `devicePointer != NULL` and serves
  `H5FD_CTL_MEM_COPY` per call; HDF5 develop still issues one `H5FD_CTL_MEM_COPY` per sequence. **Prior report:**
  hpc-io/vfd-gds #11 (2023, open): chunked netCDF writes copied back through `H5FD__gds_ctl`; maintainer: the
  chunk-cache path "is not well-adapted for the GDS VFD yet". F5's novelty statement now cites it (the qualitative
  staging is known; the per-row mechanism, magnitude, HMM misclassification and fix are not).
- F2 (fastsafetensors / UVM): fastsafetensors latest 0.5.0 (2026-10-17); open-gpu-kernel-modules latest tag
  620.73.04 (loop unchanged, checked 2026-11-28). No open-gpu-kernel-modules issue mentions `cuFileBufRegister`;
  #1431 involves `vm_insert_page` but is a context-init OOM on sysmem, unrelated.
- F6 (DeepSpeed): present in v0.20.2 and master; no issue (E4).

## E15. DeepSpeed FastPersist checkpoint writes: torch.save vs FastFileWriter aio vs GDS

**Question.** DeepSpeed's second GDS user is the FastPersist checkpoint writer (`deepspeed.io.FastFileWriter`,
`checkpoint.writer.type = FAST` with `aio.use_gds`): `torch.save(state_dict, writer)`; in GDS mode its double I/O
buffer is a pinned GPU tensor. Stock PyTorch 2.11's `torch.save` never calls the writer's direct
`save_torch_storage_object_list` (no reference in `torch/serialization.py`); it copies each CUDA storage to host and
calls `writer.write(bytes)`. What does that cost?

**Setup.** `workloads/survey/ds_fastpersist.py`: 4 GiB GPU state dict (64 bf16 tensors), 1 GiB I/O buffer, 1 MiB
blocks, QD 32, 8 threads; plain `torch.save` + `fsync`, FastPersist aio, FastPersist GDS; 4 reps, cold cache; every
save reloaded to GPU and compared exactly. Traces of 1 GiB saves with the wheel CUDA-runtime tracer
(`~/dc-prefix-wheelcudart`, links pointed at ds-venv's libcudart and libcufile for the runs, restored after).
Raw `deepspeed/e15_fastpersist.jsonl`, `deepspeed/e15_trace_{gds,aio}.pfw.gz`.

| 4 GiB GPU state dict, P2PDMA | save (4 reps) | FastPersist's own write time |
|---|---|---|
| `torch.save` + fsync | 9.40–9.50 s | |
| FastPersist aio (pinned host buffer) | **5.09–5.26 s** | 0.70–0.78 s |
| FastPersist GDS (pinned GPU buffer) | 5.92–5.98 s | 1.83–1.84 s |

(A first smoke run had one aio save at 19.4 s while a tracer build ran on other cores; not repeated in 4 reps.)

**What GDSight shows** (1 GiB): both modes have one 1 GiB D2H `cudaMemcpyAsync` set (`torch.save` copying storages
to host) and one 1 GiB H2D set from the verification reload; GDS mode adds 116 more H2D copies, 1 GiB, refilling the
GPU I/O buffer before three 1 GiB `cuFileWrite`s (P2PDMA writes from the pinned buffer). The checkpoint goes
GPU → host → GPU → NVMe.

**Result.** FastPersist is 1.8× faster than `torch.save` + fsync in both modes, but on stock PyTorch its GDS mode is
16% slower than its aio mode, because the data crosses PCIe twice before GDS writes it. Observation O6. Whether the
DeepSpeed engine's own checkpoint path differs (it calls the same `torch.save`) was read in code, not run.

## E16. A VFD-only fix for F5's chunk-cache-off path: `read_selection` in hpc-io vfd-gds

**Question.** With the chunk cache off (or chunks larger than it), HDF5 2.x uses selection I/O when the driver
implements `read_vector` or `read_selection` (`H5F_has_vector_select_io`, `H5D__chunk_may_use_select_io`): one
(file selection, memory selection) pair per chunk. vfd-gds 1.0.3 implements neither, so HDF5 issues one driver read
per chunk row (F5: 1 KiB `cuFileRead`s, 5× device bytes). Can the VFD alone fix this path, on stock HDF5?

**Change** (local; `workloads/survey/patch_vfd_read_selection.py`, diff `workloads/survey/patches/vfd-gds-1.0.3-sel.diff`,
188 added lines incl. the pointer fix): `H5FD__gds_read_selection`. Device destination: if file and memory
selections are each one contiguous sequence, one `cuFileRead` straight into the destination; otherwise one
`cuFileRead` of the selection's bounding file range into a per-file registered device scratch buffer, then the
pieces copied device-to-device, merged into `cudaMemcpy2D` runs. Host destination, or a bounding range > 4× the
selected bytes (+1 MiB) or > 256 MiB: HDF5's `H5FDread_from_selection` (previous behaviour). Variant `sel`, built
against stock HDF5 2.3.0 (`~/vfd-gds-sel`, `h5_gpu_read_sel`).

**Runs.** `h5_m2d_runs.sh` with `RDCC=0` and `RDCC=default`, 3 reps for `sel`, 1 rep for stock with the cache off
(4 GiB 256² takes 514 s); every element verified; 120 runs, 0 failures. Raw `legate/e16_h5_sel_{cache0,cachedef,cache0_stock}.jsonl`.

| into GPU memory, chunk cache off | stock | `read_selection` | default driver → host |
|---|---|---|---|
| 4 GiB, 256² chunks | 514.2 s (1 run) | **5.18 s** (5.16–5.19) | 3.82 s |
| 4 GiB, 1024² chunks | 132.1 s (1 run) | **2.40 s** (2.39–2.41) | 3.78 s |
| 4 GiB, 16 × 32768 / contiguous | 2.49 / 1.36 s | 2.50 / 1.37 s | 3.42 / 3.34 s |
| 256 MiB, 256² chunks | 32.6 s (E3 era) | **0.334 s** | 0.251 s |

With the default cache (chunks fit, so HDF5 keeps the cached path and the selection code is not used) `sel` matches
stock into GPU memory (256²: 63.6 vs 61.1 s, the cached-path defect needs the HDF5-side patch of E3), and host
destinations get the pointer fix (18.8 → 5.1 s). A suspected regression on the row-chunked file with the default
cache (two of three `sel` runs at 3.17 s) did not repeat when stock and `sel` were alternated (1.81–1.83 vs
1.83–1.84 s); it is the bimodality seen on that file in every variant.

**Result.** On stock HDF5 2.3.0, a VFD-side `read_selection` makes the cache-off path 55–99× faster for 2-D chunks.
For 1024² chunks it beats reading to host (2.40 vs 3.78 s); for 256² chunks it is still 1.4× slower than the host
path (5.18 s: 16,384 serial 256 KiB reads at queue depth 1 plus one 2-D copy each; issuing the chunk reads
concurrently would be the next step). The two prototypes cover the two paths: E3 (HDF5 + VFD) for the default cache,
E16 (VFD only) for the cache off. Combined with an application or default setting of `rdcc_nbytes = 0` for GPU
reads, E16 alone fixes F5 without any HDF5 change.

## E17. The VFD-only fix with concurrent chunk reads

**Change** (local; `workloads/survey/patch_vfd_read_selection_mt.py`, diff `workloads/survey/patches/vfd-gds-1.0.3-selmt.diff`,
301 added lines in all): E16's `read_selection`, restructured. The main thread plans every selection of the call
(HDF5 passes all chunks of an `H5Dread` at once; dataspace calls stay on the main thread), then
`H5FD_GDS_SEL_THREADS` workers (default 8) run the plans: direct `cuFileRead`, or `cuFileRead` into a per-worker
registered scratch buffer plus its `cudaMemcpy2D` runs. Variant `selmt`, stock HDF5 2.3.0.

**Thread sweep** (4 GiB, 256² chunks, cache off, one run each): 1 thread 5.11 s, 4 → 1.79 s, 8 → 1.54 s, 16 → 1.54 s.

**Runs.** 3 reps, cold cache, every element verified, 110 runs, 0 failures; 3-D stock with the cache off one run
each. Raw `legate/e17_h5_selmt_{cache0,cachedef,3d}.jsonl`.

| into GPU memory, chunk cache off (median of 3) | stock | `selmt` | default driver → host |
|---|---|---|---|
| 4 GiB, 256² chunks | 514.2 s | **1.54 s** | 3.89 s |
| 4 GiB, 1024² chunks | 132.1 s | **1.39 s** | 3.83 s |
| 4 GiB, 16 × 32768 (full width) | 2.49 s | **1.38 s** | 3.42 s |
| 4 GiB, contiguous | 1.36 s | 1.36 s | 3.35 s |
| 1 GiB, (1, 256, 256) | 130.1 s | **0.39 s** | 0.95 s (E11) |
| 1 GiB, (8, 128, 128) | 251.1 s | **0.41 s** | 1.03 s (E11) |
| 1 GiB, (1, 2048, 2048) | 0.40 s (E11) | 0.35 s | 0.85 s (E11) |
| 256 MiB, 256² chunks | 32.6 s | **0.10 s** | 0.24 s |

With the default cache, `selmt` equals stock for GPU destinations (cached path; needs E3's HDF5 change) and gets the
pointer fix for host destinations; host destinations with the cache off keep the per-sequence fallback (9.6 s for
4 GiB 256², vs 10.7 s stock).

**Result.** On stock HDF5 2.3.0, chunk cache off plus a ~300-line VFD change reads every chunked layout tested into
GPU memory at 2.6–3.1 GB/s, i.e. at or near this drive's rate and as fast as a contiguous read, 2–2.8× faster than
the default driver reading into host memory, and 55–617× faster than the same read today. This makes F5's fix
complete for GPU reads without an HDF5 change; the E3 HDF5-side request remains the fix for the default-cache path
and for writes.

## E18. Write side of the VFD-only fix: `write_selection`

**Change** (local; `workloads/survey/patch_vfd_write_selection.py`, diff `workloads/survey/patches/vfd-gds-1.0.3-selw.diff`,
on top of E17): `H5FD__gds_write_selection`. Device source: one `cuFileWrite` straight from the source when file and
memory selections are each one contiguous sequence; when only the file range is contiguous (a whole chunk), the
strided rows are gathered into a per-worker registered device scratch buffer with `cudaMemcpy2D` and written with one
`cuFileWrite`; file selections with gaps, host sources and ranges over 256 MiB go through `H5FDwrite_from_selection`,
so unselected file bytes are never overwritten. 8 worker threads. `h5_gpu_write.c` gained a chunk-cache argument.

**Runs.** 256 MiB (8192²) from GPU memory, chunk cache 0, 3 reps, cold cache, every write verified by reading back
with the default driver. Raw `legate/e18_h5_write_sel.jsonl`. One-run smoke checks also covered the default cache
(256²: 4.38 stock vs 4.35 s, the cached path needs E3's HDF5 change), full-width chunks (0.57 vs 0.58 s) and
contiguous datasets (0.29 vs 0.29 s): no regression.

| 256 MiB from GPU memory, chunk cache off | `H5Dwrite`, stock | `H5Dwrite`, patched | total incl. create + close + fsync: stock / patched | default driver from host: `H5Dwrite` / total |
|---|---|---|---|---|
| 256² chunks | 16.18–16.35 s | **0.59–0.62 s** | 17.12 / 1.49 s | 0.096 / 0.48 s |
| 1024² chunks | 6.59–6.74 s | **0.54–0.56 s** | 7.53 / 1.44 s | 0.088 / 0.47 s |

**Result.** 11–27× faster writes from GPU memory with the cache off, on stock HDF5. Not faster than the host path
for writes on this drive: the default driver's `H5Dwrite` lands in the page cache (0.1 s, 0.48 s with fsync), while
the GDS writes run at ~0.45 GB/s O_DIRECT, and creating a file through the GDS VFD costs ~0.9 s of cuFile open (O5).


## Driver upgrade (2026-11-29, user-approved; MorphLLM parked)

From E19 on, the node runs **driver 615.71.09** (open kernel modules, Ubuntu `nvidia-driver-615-open`, DKMS for
6.8.0-1051-nvidia) and **nvidia-fs 2.31.5**. Both were loaded by a module reload without a reboot (GPU idle, no
processes). Installed alongside, with nothing removed:
- cuFile **1.20.0.107** (`libcufile-13-5`, `libcufile-dev-13-5`, `gds-tools-13-5`, `cuda-nvcc-13-5`, `cuda-cudart-dev-13-5`);
- for bisecting, `libcufile-13-0` (1.15.1), `-13-2` (1.17.1) and `-13-4` (1.19.1).

The install hit one file conflict (`libnvidia-gl-615` vs `libnvidia-egl-xcb1`/`-xlib1`, over two EGL platform JSON
files that this headless node doesn't use). It finished with `--force-overwrite`.

The CUDA 13.5 packages switched the `cuda` and `cufile.json` alternatives to 13.5. I set both back by hand
(`/usr/local/cuda` → 12.8, `/etc/cufile.json` → the 12.8 P2PDMA config), so every earlier script and venv runs
unchanged. cuFile 1.20 runs use `~/driver-upgrade/cufile-1.20-p2pdma.json` (the 13.5 template with
`properties.use_pci_p2pdma` and `block.nvme.use_pci_p2pdma` set to true) and
`LD_LIBRARY_PATH=/usr/local/cuda-13.5/targets/x86_64-linux/lib`. The driver reports CUDA UMD 13.4.

The pre-upgrade package list, DKMS and module state, and the install logs are in `driver615/upgrade_state.tgz`.
Rollback: `apt install nvidia-driver-570-open=570.211.01-0ubuntu1` (CUDA repo) and `nvidia-fs=2.28.4-1`.

**Transport check for cuFile 1.20.** With the P2PDMA config, cuFile 1.20 no longer sets `CU_FILE_NVME_P2P_SUPPORTED`
in the `cuFileDriverGetProperties` `dstatusflags` (`cufile_env_probe`: `p2pdma_bit` is 0, against 1 for 1.13). It
does use P2PDMA:
- its log says "cuFile enabled with P2PDMA mode";
- strace shows the data read as `O_DIRECT` `pread64`s on the data file (the P2PDMA pattern), with no data `ioctl`s to
  `/dev/nvidia-fs*` (`driver615/e21_transport_strace.txt`).

A tool that tells the transports apart by that bit would report a 1.20 P2PDMA process as not using P2PDMA.

## E19. F4's microbenchmark on driver 615, cuFile 1.13 → 1.20

**Setup.** `workloads/survey/drv_stream_runs.sh` runs `stream_async_bench.py`: 64 × 14 MiB `cuFileWriteAsync`, then
`cuFileReadAsync`, on one registered stream, through the same Python bindings LMCache uses. The script now records
`cuFileGetVersion`. 3 reps for 1.13 and 1.20, 2 reps for 1.15, 1.17 and 1.19. Raw: `driver615/e19_stream.jsonl`,
`driver615/e19_stream_bisect.jsonl`.

| driver 615, P2PDMA | write: in calls / total | read: in calls / total (GiB/s) |
|---|---|---|
| 1.13, `0x7` | 1.03–1.07 / 1.07–1.10 s | 0.57–0.59 / 0.59–0.61 s (1.43–1.47) |
| 1.13, unregistered | 1.08–1.10 / 1.12–1.14 s | 0.59–0.62 / 0.62–0.66 s |
| 1.13, `0xF` | 0.12 / 0.94–0.96 s | 0.21 / 0.36 s (2.40–2.42) |
| 1.15.1, 1.17.1, 1.19.1, `0x7` | 1.05–1.10 / 1.09–1.13 s | 0.59–0.61 / 0.61–0.63 s |
| **1.20, `0x7`** | **0.55 / 0.97 s** | **0.20 / 0.36 s (2.40–2.43)** |
| 1.20, unregistered | 0.89–0.93 / 1.00–1.06 s | 0.34–0.35 / 0.40–0.41 s (2.15–2.22) |
| 1.20, `0xF` | 0.12 / 0.94–0.96 s | 0.21 / 0.36 s |

**Result.**
- The new driver changes nothing: cuFile 1.13 on driver 615 matches 1.13 on 570.
- cuFile 1.15–1.19 behave like 1.13.
- cuFile 1.20 changes the behaviour (GDS 1.20, CUDA 13.5, release notes dated Nov 17, 2026):
  - with `0x7`, reads now return as early as with `0xF`;
  - writes with `0x7` spend half as long inside the call, but that is still about half the write time;
  - unregistered streams improve less.
- The 1.20 release notes don't mention this (checked 2026-11-29). They list cuObject changes, static GPU topology,
  sparse-file P2P compatibility mode on by default, and "Improved reliability, validation, error handling…",
  and nothing about the stream API.

## E20. F4 end to end: vLLM + LMCache GDS L1 on driver 615, cuFile 1.13 and 1.20

**Setup.** `workloads/survey/lmc_runs.sh`, which now takes `LMC_LD` (the directory the server's `libcufile.so`
resolves from) and `TAG`. Same workload as F4: 7B, 16 × 8,000 tokens, prefix cache off. 2 reps per arm; flags
restored to `0x7` afterwards.
- The `driver` field in this file is empty because of a quoting bug in the node copy of the script. All runs are on
  615.71.09.
- For cuFile 1.20 in the server: `LMC_LD=/usr/local/cuda-13.5/targets/x86_64-linux/lib` and the 1.20 P2PDMA config.
  With that path, the same bindings in the same venv report `cuFileGetVersion` 1200.

Raw: `driver615/e20_lmc.jsonl`.

| driver 615, round 2 (round 1) | cuFile 1.13 | cuFile 1.20 |
|---|---|---|
| no LMCache (recompute) | 7.93–7.96 s (8.00–8.07) | — |
| LMCache GDS L1, `0x7` (as shipped) | **13.43–14.17 s** (9.54–10.55) | **5.51–5.55 s** (8.55–8.89) |
| LMCache GDS L1, `0xF` | 4.97–5.00 s (8.67–8.70) | 4.99–5.01 s (8.64–8.73) |

**Result.** F4 holds on the current driver with every cuFile version before 1.20. With cuFile 1.20, LMCache as
shipped recovers most of the loss: 5.5 s against 14 s. It is still 10% behind `0xF` in round 2, and round 1 is
still 3% slower because the writes still block.

## E21. F2, C6 and O5 on driver 615 (and cuFile 1.20)

**Setup.** `workloads/survey/drv_checks.sh` (steps: reg, vllm, batch, open). Raw: `driver615/e21_*.jsonl`.

**Results.**
- **F2, registration** (KvikIO `memory_register`, `reg_once.py`, 3 reps): unchanged from driver 570
  (0.75–0.82 s / 0.03 s).
  - P2PDMA: 1 GiB 0.194–0.200 s, 4 GiB 0.741–0.744 s.
  - nvidia-fs: 1 GiB 0.017–0.018 s, 4 GiB 0.027 s.
  - Driver 615's `uvm_va_range_device_p2p_map_cpu` (`/usr/src/nvidia-615.71.09/nvidia-uvm/uvm_va_range_device_p2p.c:578`)
    still calls `vm_insert_page` one page at a time (line 601).
- **F2, vLLM 7B** "Loading weights took" (2 reps): unchanged.

  | | fastsafetensors as shipped | registration off | safetensors |
  |---|---|---|---|
  | P2PDMA | 7.97–8.02 s | 5.60–5.62 s | 7.46–7.47 s |
  | nvidia-fs | 5.43 s | 5.35–5.36 s | 7.44–7.45 s |

- **C6, batch first use** (`batch_bench.py`, batches of 16–128 × 128 KiB, one run each; `e21_batch.jsonl`,
  `e21_batch_bisect.jsonl`). Batch of 128:

  | | read, first / steady | write, first / steady |
  |---|---|---|
  | cuFile 1.13 | 33.7 / 6.0 ms | 35.4 / 16.2 ms |
  | cuFile 1.15.1 | 69.7 / 6.1 ms | — |
  | cuFile 1.17.1 | 10.9 / 7.2 ms | — |
  | cuFile 1.19.1 | 10.7 / 7.2 ms | — |
  | cuFile 1.20 | 7.6 / 7.3 ms | 16.4 / 16.5 ms |

  The first-use penalty shrinks from 1.17 and is gone in 1.20. From 1.17 on, steady-state reads in batches of 128
  are about 20% slower (7.2–7.3 against 6.0 ms; one run each, not confirmed).
- **O5, cuFile open** (`cufile_open_time`, 3 reps): 1.20 opens faster on both transports, and P2PDMA still costs
  about 0.25 s more than nvidia-fs.

  | | P2PDMA | nvidia-fs |
  |---|---|---|
  | cuFile 1.13 (unchanged) | 0.63–0.64 s | 0.36–0.40 s |
  | cuFile 1.20 | 0.28–0.32 s | 0.04 s |

## E22. GDSight on driver 615 with cuFile 1.20

**Setup.** The wheel tracer prefix (`~/dc-prefix-wheel`) probes libcufile through
`/var/lib/gdsight/libcufile-wheel.so`. Pointing that link at `libcufile.so.1.20.0` traced cuFile 1.20 with no rebuild;
the link was restored to the survey-venv wheel afterwards. Traced: `stream_async_bench.py` with flags `0x7` and `0xF`.
Raw: `driver615/e22_*`.

**Results.**
- All 64 + 64 async ops were recorded, and the cuFile log says "cuFile enabled with P2PDMA mode".
- `write_inside.py` counts NVMe write commands issued while the enqueue call is still running
  (`driver615/e22_write_inside.txt`):
  - `0x7`: 430 of 432 are inside the call, and the median call writes 14 MiB inside it;
  - `0xF`: the median call writes 0 MiB inside it.

  The trace shows directly what E19 measured from outside: 1.20 makes `0x7` reads asynchronous, but its write calls
  still wait for their I/O. (Correction, E31: the device commands are issued by cuFile's own I/O thread, not by the
  calling thread; the call waits for it. An earlier version of this line said "run in the calling thread".)
- `async_ops.py` attributes no child I/O to the read ops for either flag. On the stream path, both 1.13 and 1.20
  submit through `io_submit` on the data file (strace of an 8-chunk run: 1.13 makes 14 submissions per 14 MiB op,
  1.20 makes one), and the tracer's libc `pread`/`pwrite` probes don't see `io_submit`. The NVMe commands are in the
  trace. Not fixed.

## Stack B: driver 620.70.10 + kernel 6.8.0-1068-nvidia (2026-11-29, user-approved, step 1 of 2 toward kernel 7.0)

**Install.** `nvidia-open` (620.70.10 from the CUDA repo, the newest driver offered for this host), plus
`linux-image`/`linux-headers-6.8.0-1068-nvidia` (the newest 6.8 `-nvidia` kernel; NVIDIA's GDS 1.20 notes recommend
1065 or later for an unrelated small-I/O issue). There is no `linux-modules-extra` for `-nvidia` kernels.

**One install fault.** During the headers post-install, DKMS tried nvidia-fs 2.31.5 before the 620 driver ("missing
dependencies: nvidia"). After `dpkg --configure -a`, DKMS listed nvidia-fs as installed for 1068, but after the
reboot it would not load: `disagrees about version of symbol nvidia_p2p_dma_map_pages`, `Unknown symbol (err -22)`.
`dkms remove` plus `dkms install` for 1068 fixed it. NVIDIA's release notes describe the same need, though for an
older change (rebuild nvidia-fs after nvidia.ko when the P2P interface changed at R580.82.05). A one-step upgrade
that changes driver and kernel together can therefore boot with nvidia-fs silently unloadable, and with only P2PDMA
left. GDS still worked here because this host uses P2PDMA.

**After the reboot:** `/mnt/nvme1` remounted (`data=ordered`); the P2PDMA modprobe options were still applied
(`RegistryDwords` as before). `gdscheck` passes for cuFile 1.13 (NVMe P2PDMA Supported) and 1.20 (NVMe: p2pdma,
compat; with nvidia-fs loaded: p2pdma, nvfs, compat). The driver reports CUDA UMD 13.5.

## E23. The E19–E21 re-checks on stack B

`stack_checks.sh` (node copy at `~/repro/survey/bin`; it runs `drv_stream_runs.sh`, `lmc_runs.sh` × 2 and
`drv_checks.sh`). Raw: `stack620/`.

| Stack B (620.70.10, 6.8.0-1068) | result | stack A (615, 6.8.0-1051) |
|---|---|---|
| F4 benchmark, 1.13 `0x7` write / read in calls | 1.06–1.07 / 0.59 s | same |
| F4 benchmark, 1.20 `0x7` write / read in calls | 0.55–0.56 / 0.21 s | same |
| F4 LMCache round 2, `0x7`: cuFile 1.13 / 1.20 | 13.59–14.33 / 5.54–5.56 s | 13.43–14.17 / 5.51–5.55 s |
| F4 LMCache round 2, `0xF`: cuFile 1.13 / 1.20 | 4.94–5.04 / 4.79–5.02 s | 4.97–5.00 / 4.99–5.01 s |
| F2 register 1 / 4 GiB, P2PDMA | 0.19 / 0.71–0.72 s | 0.19–0.20 / 0.74 s |
| F2 register 1 / 4 GiB, nvidia-fs | 0.01–0.02 / 0.03 s | same |
| F2 vLLM 0.32 7B: as shipped / no registration / safetensors (P2PDMA) | 7.88–7.90 / 5.56 / 7.40–7.41 s | 7.97–8.02 / 5.60–5.62 / 7.46–7.47 s |
| C6 batch of 128 read, first / steady: cuFile 1.13 / 1.20 | 33.9 / 6.0 ms; 7.7 / 7.3 ms | 33.7 / 6.0; 7.6 / 7.3 ms |
| O5 open, P2PDMA / nvidia-fs: cuFile 1.13 | 0.60–0.64 / 0.36–0.38 s | 0.63–0.64 / 0.36–0.40 s |
| O5 open, P2PDMA / nvidia-fs: cuFile 1.20 | 0.27–0.30 / 0.04 s | 0.28–0.32 / 0.04 s |

Driver 620.70.10's `uvm_va_range_device_p2p_map_cpu` (`/usr/src/nvidia-620.70.10/nvidia-uvm/uvm_va_range_device_p2p.c:578`)
still calls `vm_insert_page` per page (line 601). **Result:** nothing changes between driver 615 and 620, or between
kernels 6.8.0-1051 and 6.8.0-1068.

## E24. gds-diag on stack B, as a CUDA 12.8 user and as a CUDA 13.5 user

**Setup.** `workloads/survey/gdsdiag_stack.sh`, gds-diag from izzet/nvidia-magnum-io `21328f6` (NVIDIA's gds-diag 1.0.0
plus the runtime-check prototype). For each view, `/usr/local/cuda` and `/etc/cufile.json` point at that toolkit and at
a P2PDMA-enabled `cufile.json` (the 12.8 one in use, or the 13.5 template with the same two keys set). Each view runs:
- the static subcommands `post-install`, `config-audit`, `mount-check`, `all` and `support-matrix --live`;
- runtime-check on `gdsio` GPU-direct (`-x 0`) and CPU-only (`-x 1`) 1 GiB reads, plain and `--kernel-trace`, 2 reps.

The alternatives were restored to 12.8 afterwards. Raw: `stack620/gdsdiag/`.

| | CUDA 12.8 view (cuFile 1.13) | CUDA 13.5 view (cuFile 1.20) |
|---|---|---|
| `post-install`, `config-audit`, `support-matrix` | exit 0 | exit 0 |
| `mount-check /mnt/nvme1/gdstrace-smoke` | exit 0; P2P DMA/C2C **WARN**, "PCIe ACS redirect (optional — alternate direct path active)" | **exit 1**; P2P DMA/C2C **FAIL**, "PCIe ACS redirect", route "blocked" |
| `all` | exit 1 (FAIL PCIe ACS redirect; WARN DOCA, ext4 data mode of `/`) | exit 1 (same) |
| runtime-check `--kernel-trace`, GPU-direct | PASS "Direct GDS in this run" (1,024 `pci_p2pdma_map_segment`), 2/2 | same, 2/2 |
| runtime-check `--kernel-trace`, CPU-only | WARN "Host-staged reads despite an active direct route", 2/2 | same, 2/2 |
| runtime-check plain | INFO "not enough evidence" (P2PDMA route active) | same |

**Cause of the `mount-check` difference** (gds-diag source, `checks/gds_report.py`, `_gdscheck_parse` and
`_mark_alternate_path_exemptions`). gds-diag decides which direct route `gdscheck` reports from one `DRIVER
CONFIGURATION` line, `NVMe`:
- cuFile ≤ 1.15 prints `NVMe : Supported` and, on a separate line, `NVMe P2PDMA : Supported`. gds-diag reads the
  first line as "nvidia-fs active" and never reads the second, so it reports the P2PDMA route inactive and adds
  "Direct GDS is still available via nvidia-fs/nvfs". On this host every read takes P2PDMA (runtime-check counts 1,024
  P2PDMA mappings and 0 nvidia-fs mappings).
- That misreading is also what downgrades the ACS failure: an ACS FAIL in the P2PDMA report is exempted when the
  native route is active.
- cuFile 1.16+ prints `NVMe : p2pdma, nvfs, compat`. gds-diag then reads both routes correctly, nothing exempts the ACS
  FAIL, and `mount-check` exits 1, calling the route "blocked".

**What happens on this host.** The P2PDMA route runs at the drive's rate across that same ACS-redirected path:
2.9–3.0 GiB/s, 1,024 P2PDMA mappings per 1 GiB, every survey run since 2026-11-27. The kernel allows P2PDMA through
the host bridge here (AMD EPYC 7763).

**Result: two gds-diag problems.** Neither is in the runtime-check prototype, which gives the right verdict in both
views.
1. On cuFile ≤ 1.15, gds-diag's static checks misidentify a P2PDMA host as an nvidia-fs host.
2. Its ACS check treats ACS redirect as a hard block for P2PDMA. On cuFile 1.16+ output this makes `mount-check` fail
   (exit 1) on a host where P2PDMA works at full rate; with 1.13 the same failure is hidden only by problem 1.

This is ledger card D1. Draft a report; nothing has been sent.

## E25. Current vLLM on stack B: vLLM 0.34.0 (CUDA 13), F2 and InstantTensor

**Setup.** A fresh venv, `~/vllm034-venv`: vLLM 0.34.0, PyTorch 2.14.0+cu130, fastsafetensors 0.5.0, instanttensor
0.2.3, kvikio-cu13 26.10. It doesn't run on driver 570. PyTorch's bundled cuFile is `nvidia-cufile` **1.15.1.6**, a
version with F4's blocking stream calls (E19). The PyPI `nvidia-cufile` 1.20.0.107 is not what vLLM 0.34 pins.

Runs: `vllm_load_sweep.sh` and `vllm_it_sweep.sh` with `PY=~/vllm034-venv/bin/python`, 2 reps, cold cache, 7B
checkpoint. The first engine start took 118 s (one-time compile caches); later starts took ~30 s. Raw:
`stack620/vllm034/`.

| vLLM 0.34 "Loading weights took" | P2PDMA | nvidia-fs |
|---|---|---|
| fastsafetensors, as shipped | **7.69–7.71 s** | 5.41–5.42 s |
| fastsafetensors, registration off | 5.57–5.59 s | 5.33 s |
| safetensors (no GDS) | 7.38–7.41 s | 7.39–7.40 s |
| InstantTensor, CUFILE backend | 5.84–5.88 s | 5.36–5.45 s |
| InstantTensor, URING backend | 7.17–7.23 s | — |

**Result.** F2 holds on the current vLLM release, driver and kernel. On P2PDMA, fastsafetensors as shipped is 38%
slower than with registration off, and no faster than vLLM's non-GDS loader. InstantTensor's cuFile backend avoids it
(C12).

**Also tried.** Running upstream gds-diag `main` (`d53d0360`) on the node was blocked by the session's permission
policy. Upstream `checks/gds_report.py` (read, not run) has the same `_gdscheck_parse` route logic (line 1188) and the
same ACS exemption list as the fork, so D1 is expected to be unchanged there.

## Stack C: driver 620.70.10 + kernel 7.0.0-1025-nvidia (HWE), step 2 of 2

**Install.** `linux-image-nvidia-hwe-24.04` and `linux-headers-nvidia-hwe-24.04` (7.0.0-1025.26~24.04.1). The
HWE meta also pulls Ubuntu's own prebuilt `linux-modules-nvidia-fs-7.0.0-1025-nvidia`; DKMS's copy in `updates/dkms`
takes precedence ("Original modules exist"). DKMS built nvidia 620.70.10 and nvidia-fs 2.31.5 for 7.0, and I
force-rebuilt nvidia-fs before rebooting, from the running 6.8.0-1068.

**nvidia-fs failed to load after the reboot again** (`disagrees about version of symbol nvidia_p2p_get_pages_persistent`
/ `nvidia_p2p_dma_map_pages`, err -22). The forced rebuild had not helped. This time the cause was found.

## E26a. nvidia-fs 2.31.5's DKMS build takes nvidia symbol versions from the running kernel, not the target kernel

**Cause.** nvidia-fs gets the `nvidia_p2p_*` symbol CRCs from `create_nv.symvers.sh`:
- the script's target kernel is `KVER=${1:-$(uname -r)}`;
- with a recent nvidia.ko (relative CRCs), it reads them from `find /var/lib/dkms/nvidia -name Module.symvers -path
  "*/${nv_version}/*" -path "*/${KVER}/*"`;
- the `Makefile` calls it as `@ ./create_nv.symvers.sh` without `$(KVER)` (line 111), although DKMS passes
  `KVER=${kernelver}` to make.

So a DKMS build for any kernel other than the running one, which is what every kernel upgrade triggers, takes the
CRCs of the nvidia module built for the running kernel. The nvidia CRCs differ per kernel (`nvidia_p2p_dma_map_pages`:
0x485d6821 for 6.8.0-1068, 0x214a496f for 7.0.0-1025), so the module is refused at load after the reboot.

**Reproduced both ways** (build log line "Using nvidia DKMS Module.symvers: …"):

| build for | built while running | symbol table used | loads? |
|---|---|---|---|
| 7.0.0-1025 | 6.8.0-1068 | `620.70.10/6.8.0-1068-nvidia/…/Module.symvers` | no (after reboot) |
| 7.0.0-1025 | 7.0.0-1025 | `620.70.10/7.0.0-1025-nvidia/…` | yes |
| 6.8.0-1068 | 7.0.0-1025 | `620.70.10/7.0.0-1025-nvidia/…` | no (wrong CRCs) |
| 6.8.0-1068 | 7.0.0-1025, Makefile fixed | `620.70.10/6.8.0-1068-nvidia/…` (CRC 0x485d6821) | — (correct table) |

The same mechanism explains stack B's failed nvidia-fs load (built for 6.8.0-1068 while 6.8.0-1051 was running).

**Fix (one token):** `@ ./create_nv.symvers.sh $(KVER)` (`workloads/survey/patches/nvidia-fs-2.31.5-kver.diff`).
It is applied on the node to `/usr/src/nvidia-fs-2.31.5/Makefile` (original saved as
`~/driver-upgrade/nvidia-fs-2.31.5.Makefile.orig`), and nvidia-fs was rebuilt for 6.8.0-1051, 6.8.0-1068 and
7.0.0-1025, so every installed kernel has a loadable module.

**Upstream.** NVIDIA/gds-nvidia-fs master (`6a65099b`, v2.31.5, Oct 20, 2026) has the same `Makefile` line. Open issue
#45 (2024, "Build scripts broken completely") covers the CRC parsing in the same script, not this. NVIDIA's GDS
release notes tell users to reinstall nvidia-fs-dkms after installing nvidia.ko, which works only while the kernel
being built for is the one that's running. Not reported; draft only.

**Who it hits.** P2PDMA hosts keep working without nvidia-fs, as this one did. Hosts that need nvidia-fs (NVMe-oF,
Lustre, other distributed file systems, any non-P2PDMA setup) lose GDS on the first boot after a kernel upgrade, until
nvidia-fs is rebuilt from the new kernel.

## E26. The re-checks on stack C (driver 620.70.10, kernel 7.0.0-1025-nvidia)

`stack_c_chain.sh` (re-checks, gds-diag, vLLM 0.34; its F3 step hung, see E29). Raw: `stack620k70/`.

| | stack C (kernel 7.0) | stack B (kernel 6.8.0-1068) |
|---|---|---|
| F4 benchmark, 1.13 `0x7` write / read in calls | 1.08–1.09 / 0.60–0.61 s | 1.06–1.07 / 0.59 s |
| F4 benchmark, 1.20 `0x7` write / read in calls | 0.55 / 0.20 s | 0.55–0.56 / 0.21 s |
| F4 benchmark, `0xF` read rate | 2.51 GiB/s | 2.40–2.42 GiB/s |
| F4 LMCache round 2 `0x7`, cuFile 1.13 / 1.20 | 13.47–14.35 / 5.24–5.35 s | 13.59–14.33 / 5.54–5.56 s |
| F4 LMCache round 2 `0xF`, cuFile 1.13 / 1.20 | 4.61–4.80 / 4.49–4.76 s | 4.94–5.04 / 4.79–5.02 s |
| **F2 register 1 / 4 GiB, P2PDMA** | **0.23–0.24 / 0.88–0.90 s** | 0.19 / 0.71–0.72 s |
| F2 register 4 GiB, nvidia-fs | 0.024–0.025 s | 0.03 s |
| **F2 vLLM 0.32, P2PDMA: as shipped / no registration / safetensors** | **8.66–8.73** / 5.54–5.55 / **6.63–6.64 s** | 7.88–7.90 / 5.56 / 7.40–7.41 s |
| F2 vLLM 0.32, nvidia-fs: as shipped / no registration / safetensors | 5.39 / 5.31–5.32 / 6.63 s | 5.41–5.43 / 5.33 / 7.38–7.40 s |
| C6 batch of 128 read, first / steady: cuFile 1.13 / 1.20 | 30.5 / 6.0; 7.5 / 7.3 ms | 33.9 / 6.0; 7.7 / 7.3 ms |
| O5 open, P2PDMA / nvidia-fs: cuFile 1.13 / 1.20 | 0.62 / 0.34–0.35; 0.26 / 0.04 s | 0.60–0.64 / 0.36–0.38; 0.27–0.30 / 0.04 s |

**Result.** F4, C6 and O5 are unchanged. F2 gets worse on kernel 7.0:
- registration is 20–25% slower;
- the non-GDS loader gets faster (buffered reads: safetensors 6.6 s against 7.4 s);
- so fastsafetensors as shipped on P2PDMA is now **31% slower than not using GDS at all** (8.7 against 6.6 s), and
  57% slower than with registration off (E30 has the profile).

## E27. gds-diag on stack C; runtime-check breaks on kernel 7.0 and is fixed in the fork

`gdsdiag_stack.sh` as in E24. Raw: `stack620k70/gdsdiag/`.

**Static subcommands.** These are as on stack B: `mount-check` exits 0 (WARN, ACS exempted) in the 12.8 view and 1
(FAIL, ACS redirect) in the 13.5 view, so D1 holds on kernel 7.0.

**runtime-check `--kernel-trace` gives a wrong verdict on 7.0.**
- GPU-direct `gdsio` runs are reported as WARN "Host-staged reads despite an active direct route" (4/4).
- `kernel_counts` has no `pci_p2pdma_map_segment` entry: Linux 6.16 replaced that function with
  `__pci_p2pdma_update_state`, and from 6.17 NVMe maps block I/O with the DMA iterator API
  (`blk_rq_dma_map_iter_start`, `dma_iova_*`).
- `FunctionProfiler` silently drops functions missing from `available_filter_functions`, and the diagnosis reads the
  missing count as zero direct reads.

**New marker.** An ftrace function-profile count over one 1 GiB `gdsio` read on 7.0:

| function | GPU-direct (`-x 0`) | CPU (`-x 1`) |
|---|---|---|
| `__pci_p2pdma_update_state` | 1,024 | 0 |
| `pci_p2pdma_map_type` | 1,024 | 0 |
| `blk_rq_dma_map_iter_start` | 1,027 | 1,024 |
| `dma_iova_try_alloc` | 1,027 | 1,024 |

**Fix** (izzet/nvidia-magnum-io branch `fix/runtime-check-p2pdma-kernel7`, `3568fac`; no PR):
- use `__pci_p2pdma_update_state` when `pci_p2pdma_map_segment` is absent (first available marker, so a kernel with
  both is not double counted);
- when neither is present, report the P2PDMA route as inconclusive instead of host-staged;
- add 3 tests, update DESIGN.md and CHANGELOG.

The full suite passes on the node (Linux). The 4 failures in a Windows checkout happen without the change too.

**E27b, re-run with the fix:** 8/8 verdicts correct on 7.0 (GPU-direct PASS with 1,024 `__pci_p2pdma_update_state`,
CPU-only WARN), in both views (`stack620k70/gdsdiag-fixed/`).

**Measurement note.** I ran the ftrace profile and a manual `gdsio` while `stack_c_chain.sh` was running vLLM loads
(20:34–20:37). The first profile's 0.33 GiB/s and 12,256 `iomap_dio_rw` were that overlap, not the kernel; untraced
`gdsio` reads at 1.80 GiB/s. The vLLM 0.34 r1 runs in that window are marked disturbed; E28b adds a clean rep.

## E28. vLLM 0.34 on stack C

Same as E25. Raw: `stack620k70/vllm034/` (r1 at 20:33–20:37 possibly disturbed, see E27; r3 in `sweep_r3.jsonl`).

| vLLM 0.34 "Loading weights took", kernel 7.0 | P2PDMA | nvidia-fs |
|---|---|---|
| fastsafetensors, as shipped | 8.26–8.28 s | 5.39 s |
| fastsafetensors, registration off | 5.56–5.59 s | 5.32 s (r1: 5.73, disturbed) |
| safetensors (no GDS) | 6.61–6.62 s | 6.61–6.62 s |
| InstantTensor CUFILE | 5.91–5.93 s | 5.34–5.36 s |

## E29. F3 on kernel 7.0 (GDSight's own tracer had to be fixed first)

**GDSight did not start on kernel 7.0.** The tracer server exits before tracing, and the traced command waits until
its timeout. There were two causes, both in the datacrumbs fork (fixed on branch `fix/kernel-6.17`, `3e4ed3f`; no PR):
1. **Verifier limit.** 7.0's verifier rejects `cuFileBatchIOSubmit_entry` with "Argument list too long" (E2BIG,
   complexity limit). Two inlined loops of up to 256 entries, each emitting a ring-buffer record, pass on 6.8 but not
   on 7.0. Fix: the three batch loops run through `bpf_loop()` (kernel 5.17+), so the verifier checks the body once.
2. **Missing kprobe target.** The p2pdma plugin kprobes `pci_p2pdma_map_segment`, which 7.0 lacks, and libbpf fails
   the whole skeleton (`failed to create kprobe … No such file or directory`). Fix: `p2pdma_dmaiter.bpf.c` probes
   `__pci_p2pdma_update_state`, with config `izzet-gdstrace-node-wheeldmaiter` and node prefix
   `~/dc-prefix-wheeldmaiter`. GDSight's `op_table.py`, `async_ops.py` and `trace_hdf5_gds_p2pdma.sh` accept either
   event name.

**Check.** A traced 256 MiB KvikIO read on 7.0: 64 `cuFileRead`, 256 `__pci_p2pdma_update_state`, 256 NVMe commands;
`op_table`: 256 commands attributed by address and time, `p2p_without_op` 0.

**F3 on 7.0** (`reg_stall.py both`, 4 GiB × 2 registrations, 3 reps; raw `stack620k70/f3/`):

| KvikIO reader during a P2PDMA registration | kernel 7.0 | kernel 6.8 (F3) |
|---|---|---|
| untraced | 2.54–2.74 GiB/s (otherwise 2.87) | 2.88 GiB/s |
| under the GDSight tracer | **0.30 GiB/s** (otherwise 2.52–2.67) | 0.19 GiB/s |

**Result.** F3 holds on the newest kernel, as the source predicted (the speculative uprobe lookup gives up while
`mmap_lock` is write-held). Untraced readers also slow slightly during registration on 7.0 (2.54–2.74 against
2.87 GiB/s outside), unlike on 6.8.

## E30. Why registration is slower on kernel 7.0

`reg_profile.bt` (on-CPU kernel stacks while `cuFileBufRegister` runs, 4 GiB; 2 reps; `stack620k70/regprof/`;
summarized with `workloads/survey/kstack_leaf.py`). It is the same `uvm_va_range_device_p2p_map_cpu` → `vm_insert_page`
loop:
- 2,925–2,968 samples against 2,462 on 6.8, i.e. 20% more CPU time per registration;
- on 7.0, `vm_insert_page` goes through an extra `insert_page` layer and `set_ptes` (`insert_page` in 80–82% of
  samples);
- leaves: `insert_page_into_pte_locked` 20%, `get_locked_pte` 10%, `walk_to_pmd` 9%, `pte_offset_map_lock` 9–10%.

The per-page cost of F2 therefore grows with the kernel's mm changes, independent of the driver. The batched
`vm_insert_pages` patch (F2) takes one page-table walk and lock per 512 pages, so it should help more here; not
re-measured (it needs the module swap again).

## E31. GDSight trace of the LMCache server in the F4 workload on kernel 7.0: cuFile 1.13 vs 1.20

**Question.** E20 found that cuFile 1.20 brings LMCache as shipped (`0x7`) from 14 s to 5.5 s in round 2, still about
10% behind `0xF`. What does the server do differently, and where does the remaining gap come from?

**Setup.** `workloads/survey/lmc_trace_k70.sh` runs `lmc_trace.sh` under the kernel-7.0 tracer
(`~/dc-prefix-wheeldmaiter`, link pointed at the cuFile under test) for three variants: cuFile 1.13 `0x7`, 1.20
`0x7` and 1.20 `0xF`. The analysis tools are `tools/async_inside.py` and `tools/async_threads.py`. Raw:
`stack620k70/lmc_trace/`.

**A GDSight bug found on the way (fixed).** The first attempt produced 0-byte traces and left the tracer server
running into the next run:
- `datacrumbs_run` runs under `set -eo pipefail`;
- the LMCache server, stopped with SIGINT, exits non-zero, so the script ended before its server-stop step and the
  trace was never written. A test app that just exits non-zero reproduces it.

Fixes:
- izzet/datacrumbs `fix/kernel-6.17`: record the app's exit status, always stop the server, then exit with that status;
- the installed copies on the node were patched the same way;
- `tools/trace_cmd.sh` now stops a leftover server and refuses an empty trace instead of reporting success.

This most likely went unnoticed because earlier traced apps exited 0. The original 6.8 LMCache trace was written, so
its server must have exited 0 then.

| traced, kernel 7.0 | cuFile 1.13, `0x7` | cuFile 1.20, `0x7` | cuFile 1.20, `0xF` |
|---|---|---|---|
| round 1 / round 2 (client) | 9.50 / 13.58 s | 8.55 / 5.25 s | 8.72 / 4.74 s |
| store calls (496 × 14 MiB): p50 / p90 | 16.6 / **69.7 ms** | 17.5 / 19.6 ms | 17.1 / 17.2 ms |
| store write commands issued while a store call runs | 6,425 of 6,987 | 3,989 of 6,983 | 4,928 of 6,982 |
| …of those, issued by the calling thread | 0 | 0 | 0 |
| retrieval: `cuFileReadAsync` ops / MiB | 170 / 1,372 | **623 / 5,012** | **678 / 5,460** |
| retrieval call p50 | 5.7 ms | 3.1 ms | 2.9 ms |
| round-1 store data still being written during retrieval | 26 MiB | 247 MiB | 350 MiB |

**Results.**
1. **cuFile's own thread does the I/O; the "async" call waits for it.** Each server has one cuFile I/O thread, which
   issues every store and retrieval command (6,944 MiB of writes). The caller issues none in any variant, nor in the
   E22 benchmark traces or the original 6.8 trace. So "blocks" means the call returns only when that thread is done.
   Only the thread ids in a per-operation trace show this. *(Corrected by E32: Nsight Systems shows it too, from cuFile's
   NVTX ranges and its syscall trace.)*
2. **On this drive, stores are drive-bound with either flag.** 14 MiB at the drive's ~0.8 GB/s write rate takes about
   17 ms, the median store call in all three runs. With `0xF` the call waits on cuFile's queue (backpressure) instead
   of on its own I/O. What 1.20 removes is 1.13's long tail (p90 70 → 20 ms) and with it ~1 s of round 1.
3. **The remaining 10% gap is retrieval volume, not blocking.** With `0x7`, round 2 retrieves 8% less KV than with
   `0xF` (5,012 against 5,460 MiB, 623 against 678 chunk reads), so it recomputes more. Both runs are still writing
   round-1 data when retrieval starts (247 and 350 MiB), so a store backlog at the drive does not explain the
   difference. Why fewer chunks are available with `0x7` (for example, when LMCache sees a store as complete) is not
   yet determined; it needs LMCache-side events in the trace.
4. **runtime-check would pass all three runs** (direct GDS, P2PDMA). The client sees only the round times.

## E32. Head-to-head: the same runs under every tool, with Nsight Systems at full strength

**Why.** The pitch says gds-diag + GDSight show things other tools cannot. Until now that rested on comparisons with
iostat, strace and cuFile statistics, never with NVIDIA's own profiler. Here every tool gets the same cold-cache run of
three cases, and Nsight Systems is used with every storage-related option it has, its own post-processing, and SQL
over its exported report. A cell below says only what that tool's output contains.

**Setup.** Stack C (driver 620.70.10, kernel 7.0.0-1025-nvidia), cuFile 1.20 in all three cases (Nsight's GDS
counters need GDS 1.16+; for C3 the KvikIO wheel's libcufile was pointed at 1.20 for the runs and restored).
- C3: KvikIO 26.10, `rag_mixed.py` (200 × 1 MiB + 2,000 × 3 KiB reads, 8 threads).
- F5: HDF5 2.3.0 + hpc-io vfd-gds 1.0.3, one `H5Dread` of the 256 MiB 256²-chunked file into GPU memory.
- F4: `stream_async_bench.py`, 64 × 14 MiB, flags `0x7` (LMCache's).

Tools:
- untraced, with iostat, `/proc/diskstats` and the nvidia-fs counters;
- cuFile statistics (`cufile_stats` 3, read with cuFile 1.20's `gds_stats -l 3`);
- `strace -f`;
- Nsight Systems **2026.5.2**, run as root. It is the newest in the CUDA repo and is installed beside 2024.6.2;
  `/usr/local/bin/nsys` now points to it.
- gds-diag runtime-check `--kernel-trace` (fork, `3568fac`);
- GDSight, with a new kernel-7.0 prefix that also has the CUDA runtime copy probes (`~/dc-prefix-wheelcudartdmaiter`,
  config `izzet-gdstrace-node-wheelcudartdmaiter`).

| Nsight configuration | options |
|---|---|
| `nsys` | `--trace=cuda,nvtx,osrt,gds --gds-metrics --syscall=process-tree --storage-metrics --storage-devices=nvme1n1` |
| `nsys_nogdsm` | the same without `--gds-metrics` |
| `nsys_gdsonly` | `--trace=gds` only |
| `nsys_deep` | `nsys` + `--cudabacktrace=all --osrt-backtrace-threshold=0 --backtrace=dwarf` (+ Python sampling) |
| `nsys_max` | `nsys_deep` + `--osrt-file-access=true`, `--ftrace=nvme/nvme_setup_cmd,nvme/nvme_complete_rq,block/block_rq_issue,block/block_rq_complete`, `--gpu-metrics-set=ga100`, `--cuda-trace-all-apis`, `--cuda-memory-usage`, `--run-as` |

Post-processing:
- `nsys stats`: cuda_api_sum, cuda_gpu_mem_size_sum, cuda_gpu_mem_time_sum, nvtx_sum, osrt_sum, syscall_sum;
- `nsys analyze`: cuda_memcpy_sync, cuda_memcpy_async, cuda_api_sync, gpu_gaps, gpu_time_util;
- the `file_access_sum` and `storage_util_map` recipes;
- SQL over the exported report (`tools/nsys_nesting.py`, `tools/nsys_dev_attr.py`).

Runner `workloads/survey/h2h_runs.sh`; summaries `tools/h2h_extract.py`. Raw: `h2h/e32/` holds the small files. The
Nsight reports, traces and strace logs are on the node in `~/repro/survey/out/e32`.

**Q1. Did the data reach GPU memory directly?**

| tool | C3 | F5 | F4 |
|---|---|---|---|
| iostat, diskstats, nvidia-fs | 215.6 MiB read; nvidia-fs 0 | 256.3 MiB; 0 | 896 MiB read + 896 written; 0 |
| cuFile stats (`gds_stats` 1.20) | `Read: ok = 200`, size 0 MiB, then crashed | `ok = 940`, size 0, crashed | counts only, crashed |
| strace | 2,000 × 3 KiB + 200 × 1 MiB `pread64` on the data file | 1,024 × 256 KiB `pread64` | no `pread64`; 128 `io_submit` |
| runtime-check | PASS, 200 P2P mappings | WARN host-staged, names HDF5's chunk cache as a likely cause | PASS, 1,792 mappings |
| **Nsight** (cuFile's own NVTX ranges) | `cuFileRead` holds `cuFileHandleNVFS` + one `pread64`, then a 1 MiB device-to-device copy from cuFile's GPU buffer: data arrived in GPU memory | every `cuFileRead` holds `cufile_posix_read`: host path | `cuFileStreamSubmitIo`, `nvfs_stream_work` |
| GDSight | 200 direct (staged, unregistered buffer) | 1,051 host-staged | direct, by cuFile's I/O thread |

cuFile 1.20 emits these NVTX ranges whenever a profiler is attached. Its `profile.nvtx` key reads "deprecated: this
parameter is unused", so `--trace=gds` alone gives them. They are cuFile's self-report, and they say "NVFS" even on a
P2PDMA route.

At kernel level, `--ftrace=dma/dma_map_phys` (present on this kernel) shows the route (`h2h/e32/dmatp/`):
- a `gdsio` GPU-direct read records 256 mappings of 1 MiB inside the GPU's 64 GB BAR (`attrs` 1024, from device);
- a CPU read records none.

Nsight does not collect this by default, and reading it needs the BAR address range. The GPU PCIe RX metric rises
both during cuFile reads (5.7%) and during bounce-buffer copies (3.3%), so it does not separate the two.

**Q2. Which operations missed the direct path or waited, and why?**
- C3:
  - Nsight shows KvikIO's own NVTX ranges: 2,000 `posix_device_read`/"Buffered pread", each holding one `pread64`,
    and 2,000 host-to-device copies of 3 KiB.
  - strace shows the 2,000 × 3,072 B reads.
  - GDSight names the same 2,000 operations outside cuFile.
  - runtime-check passes the run.
- F5:
  - Nsight's `cuda_gpu_mem_size_sum` shows 262,144 host-to-device copies of 1 KiB (268 MB). Its `cuda_memcpy_sync`
    rule flags only the 3 small device-to-host copies, not those.
  - GDSight's runtime probes show the same 262,144 `cudaMemcpy`s.
- F4:
  - In Nsight, `cuFileWriteAsync` takes 15.1 ms (p50, 64 calls, one thread). Inside it the caller only waits
    (`futex`, `sched_yield`) and calls `cuLaunchHostFunc`/`cuStreamWaitValue32`. Meanwhile other threads run
    `nvfs_stream_work` with `io_submit`/`io_getevents`.
  - GDSight: 504 write commands inside the calls, all issued by other threads; one cuFile thread issues all 896.

**Q3. What did each class of operation cost at the device?** For the whole run only:
- iostat gives the mean request size (C3: 100 KiB);
- Nsight's storage metrics give device throughput over time.

Joining Nsight's own `block_rq_issue` records to its NVTX ranges by thread and time (`nsys_dev_attr.py`, about 70
lines of SQL and Python) gives per-class numbers:

| | Nsight `nsys_max` + join | GDSight `op_table` |
|---|---|---|
| C3 small reads | 2,000 commands × 8 KiB, 15.62 MiB (2.67× the 5.86 MiB asked) | 2,000 × 8 KiB, 15.62 MiB, 2.667× |
| C3 1 MiB reads | 200 × 1 MiB (+3 small) | 200 × 1 MiB |
| F5 `cuFileRead`s | 1,128 commands, 256.07 MiB | 1,127 commands, 256.05 MiB |
| F4 cuFile I/O thread | 896 MiB in `nvfs_stream_work` | 896 MiB issued by one cuFile thread |

**Q4. What did each tool cost, and did it work?** App-reported times, one run each:

| | C3 ops | F5 read | F4 write / read |
|---|---|---|---|
| untraced | 0.52 s | 3.77 s | 0.97 / 0.35 s |
| strace | 1.39 s | 3.93 s | 1.01 / 0.37 s |
| Nsight (`gdsonly` … `max`) | 0.54–0.70 s | 3.73–4.55 s | 0.97–0.99 / 0.35–0.37 s |
| GDSight | 0.55 s | 3.83 s | 0.94 / 0.35 s |

Problems met, each reproduced in every case it was tried:
- **Nsight `--gds-metrics`:**
  - The workload exits with SIGSEGV after finishing (C3, F5 and F4 in `nsys`, `nsys_deep` and `nsys_max`). Without
    the option all exit 0.
  - On P2PDMA the counters log "GDS statistics collection failed … nvidia-fs driver is not loaded … code: 5001". They
    still record cuFile read/write throughput and latency, with no path field.
- **Nsight `--ftrace`** was refused ("ftrace is in use by someone else") until `tracing_on` was set to 0. nsys reads
  `tracing_on` = 1 as another session; nothing else was tracing. It was restored to 1 afterwards.
- **Nsight `file_access_sum`** without `--osrt-file-access` lists files as "Unknown file #N" with no bytes.
- **`gds_stats` 1.20** (tool version 10) is now a live monitor (`-d` refresh):
  - In a pseudo-terminal it prints correct op counts but `Total Read Size (MiB): 0` and `Total Write Size (MiB): 0`,
    with 224 MiB moved.
  - It then crashes ("free(): invalid pointer", SIGSEGV) at `-l` 1, 2 and 3, before the per-GPU section.
  - Once its target exits it prints blank lines without end: 75 GB in 5 minutes here (deleted).
  - The 1.13 crash at process exit (O3) did not occur: 1.20 workloads with statistics on exited 0.
- **GDSight and runtime-check:** no failures on these runs (both fixed for 7.0 in E27/E29).

**Results.**
1. **Nsight shows every mechanism GDSight showed.** For these three cases, Nsight Systems 2026.5.2 at full strength shows:
   - the bypassing reads (C3, from KvikIO's NVTX);
   - the host path plus one-row copies (F5);
   - the waiting "async" call with the I/O on cuFile's threads (F4).

   Its ftrace records, joined with its NVTX ranges, reproduce GDSight's per-class device numbers to the command. Its
   `--ftrace=dma/dma_map_phys` records show the P2P route at kernel level.
2. **What Nsight does not do by itself:**
   - it has no report that joins device commands to operations (the join above is custom);
   - by default, its route evidence is cuFile's own labels;
   - its kernel-level route evidence needs a non-default tracepoint and the BAR range.
3. **So GDSight and gds-diag add integration here, not visibility:**
   - one trace whose analysis prints per-operation route, device commands and cost without custom queries;
   - a runtime-check verdict with a mitigation, in one command.

   Nsight sees things GDSight does not: cuFile's driver-API copies (`cuMemcpyPeerAsync`), CUDA stream operations,
   backtraces, GPU metrics.
4. **Corrections.** E31 result 1 ("only the thread ids in a per-operation trace show this") and the "Needs GDSight"
   checks of C3, F4 and F5 overstated what only GDSight shows; see H1 in `FINDINGS.md`.
5. **Possible improvement for runtime-check and GDSight (not tried).** `dma:dma_map_phys` is a tracepoint, a steadier
   marker than kprobing internal functions, which changed in 6.16 (T1). Whether it exists on 6.8 was not checked.

## E33. Three follow-ups to E32: NVTX arguments, hand-made probes, CPU sampling

The question: is GDSight's remaining difference that it is programmable? Raw data: `h2h/e33/`; reports on the node in
`~/repro/survey/out/e33probes`, `e33reg`.

**1. Do cuFile's NVTX ranges carry arguments?** No. In the three E32 reports no cuFile range has a payload: its ranges
carry a name, a time and a thread, but no size, offset or buffer (`tools/nsys_nvtx_payloads.py`). KvikIO's ranges do
carry the request size (`uint64Value` 1,048,576 and 3,072).

**2. Does Nsight record probes a user defines by hand?** Yes. `workloads/survey/nsys_custom_probes.sh` creates two
tracefs dynamic events and records them with `nsys --ftrace=kprobes/...,uprobes/...` during 256 MiB `gdsio` reads,
then removes them and restores `tracing_on`:
- a kprobe on `__pci_p2pdma_update_state`;
- a uprobe on cuFile 1.20's `cuFileRead` that fetches buffer, size and offset from the argument registers.

| `gdsio`, 256 × 1 MiB | kprobe `__pci_p2pdma_update_state` | uprobe `cuFileRead` (buf, size, off) |
|---|---|---|
| GPU-direct (`-x 0`) | 256 | 256, e.g. `buf=0x1001e200000 size=1048576 off=1048576` |
| CPU (`-x 1`) | 0 | 0 (gdsio does not call `cuFileRead` here) |

So someone who knows tracefs can make Nsight record GDSight's key probes, with arguments, and see them on its timeline.

What tracefs probes do not have, and GDSight's eBPF programs do:
- logic in the kernel: filtering by process, pairing entry with exit, state across events;
- reading through pointers beyond fixed offsets;
- capturing a cuFile batch array of up to 256 entries in one event (`cufile.bpf.c`).

None of the three cases in E32 needed these. Appending with `tee -a` to `kprobe_events` was refused with EINVAL on
this kernel; a shell `>>` works.

**3. Does Nsight's CPU sampling show F2's per-page registration loop?** Not here. A 4 GiB P2PDMA registration
(`reg_once.py`, KvikIO) was profiled under Nsight, as root with `--run-as`, in three ways:
- process-tree sampling with DWARF backtraces;
- system-wide sampling with frame-pointer backtraces;
- process-tree sampling with the kernel's perf throttle off (`perf_cpu_time_max_percent` 0, restored to 25).

| | registration | samples on the registering thread during it | in `vm_insert_page`/`insert_page` |
|---|---|---|---|
| Nsight, process-tree | 0.889 s | 7 | 0 |
| Nsight, throttle off | 0.885 s | 7 | 0 |
| Nsight, system-wide | 0.891 s | not windowed; 0 stacks in the loop out of 4,697 samples | 0 |
| bpftrace `profile` (E30) | 0.88–0.90 s | 2,925–2,968 | `insert_page` in 80–82% |

Other observations from these runs:
- Nsight's process-tree samples elsewhere were mostly NumPy's OpenBLAS threads spinning (62,296 of 67,927).
- Its kernel frames are unresolved addresses in the report (resolved here against `/proc/kallsyms`).
- Process-tree mode records only the kernel leaf frame.
- Why the registering thread is barely sampled while it runs in the kernel was not determined. So F2's mechanism
  still came only from bpftrace (and the driver source), not from Nsight or GDSight.

Nsight did not slow the registration (0.885–0.891 s against 0.88–0.90 s untraced), unlike GDSight's uprobes (F3).

**Result.** Nsight can be made to record arbitrary kprobes and uprobes with register and fixed-offset arguments. So
"programmable" separates GDSight from Nsight only for logic inside the probes (filtering, pairing, state, deep argument
reads), and none of the E32 cases needed that. For kernel CPU time inside a driver call (F2), neither tool showed the
cause; bpftrace did.

## E34. Observing a GDS process that is already running

`workloads/survey/attach_test.sh` starts `svc_reader.py`, a KvikIO loop of 20 × 1 MiB + 200 × 3 KiB reads per round.
After 5 s it runs each tool for 10 s. Raw: `h2h/e34attach/`.
- Nsight Systems 2026.5.2, as root, with every system-wide option: `--cuda-trace-scope=system-wide`, NVTX, GDS, OS
  runtime, `--syscall=pid-namespace`, `--sample=system-wide`, ftrace `block_rq_issue`.
- GDSight's tracer server (`~/dc-prefix-wheeldmaiter`).

| tool, started after the service | the service's cuFile/KvikIO calls | P2P mappings | NVMe commands | its syscalls |
|---|---|---|---|---|
| Nsight | 0 NVTX ranges, 0 CUDA calls | – | (system-wide ftrace only) | 33,210 `pread64` (eBPF) |
| GDSight | 3,480 `cuFileRead` | 3,480 | 3,480 | 38,700 `pread64` |

Nsight's CUDA, NVTX and GDS tracing covers only processes it launches, or, in system-wide scope, processes launched
after collection starts ("System-wide CUDA trace … processes … that are launched after collection starts"). Its kernel
sources (eBPF syscalls, sampling, ftrace) do cover running processes, and so would E33's hand-made tracefs uprobes.

GDSight's probes attach to the library file and to the kernel, so they see a running service with full per-call detail.

Pitfall met: GDSight's `datacrumbs_server_stop.sh` kills every process whose environment carries the server's run id,
which included the calling script. Starting the server in its own session (`setsid`) avoids it, as `tools/trace_cmd.sh`
already does.

## E35. Cold analysts: the same problem given to fresh agents with Nsight only or GDSight + gds-diag only

**Why.** In E32 I knew the answers, so "Nsight needs expert assembly" was an impression, not a measurement.

**Setup.** Four fresh agents, run one at a time on the node. Each got only the symptom, the node, one toolset, and a
ban on reading prior results, the other toolset, bpftrace, perf and strace.
- **Nsight arm:** Nsight Systems 2026.5.2, NVIDIA's AI skill pack that ships with it
  (`/opt/nvidia/nsight-systems/2026.5.2/skills/nsight-systems/SKILL.md`, a Preview feature), the online docs, and the
  `tracing_on` quirk.
- **GDSight arm:** the GDSight tracer prefix, `trace_cmd.sh` and `op_table.py`, documented only by their script headers
  (GDSight has no user quickstart), gds-diag with its README, and the probe-link setup note.

Both arms could use non-tracing Linux tools and write their own scripts. The F5 briefs did not say that fix variants
could be run; the C3 briefs did, for both arms. Raw: `h2h/e35/` (each arm's `log.md`, scripts and summaries).

**F5 (HDF5 chunked read into GPU memory).** Both arms found the main diagnosis: host path through HDF5's chunk cache,
262,144 one-KiB copies dominating, fix by whole-chunk copies or full-width chunks.

| | Nsight + skill pack | GDSight + gds-diag |
|---|---|---|
| time / commands | ~6 min / 24 | ~11 min / 26 |
| profiled runs / own code | 2 / 41 lines | 4 traced + 2 untraced / ~75 lines |
| only this arm reported | 92% of CPU samples inside `cudaMemcpy` from `H5FD__gds_ctl` (backtraces); GPU busy 10% | copies requested as device-to-device from host memory (the VFD's pointer misclassification; CUPTI reports the resolved kind, host-to-device); cache-off variant measured (37.8 s, 262,144 direct 1 KiB reads, 5.0× device bytes); chunk offsets not 4 KiB-aligned |
| fix variants run | none (read the brief as "the given command only") | 3 |
| friction | skill pack's helper CLI cannot run (bundled Python lacks duckdb/pyarrow/pandas); CPU sampling silently off at `perf_event_paranoid` 4 until run as root; `cuda_memcpy_sync` rule excludes host-to-device copies ≤ 64 KB, so it misses the problem; `file_access_sum` and the GDS counters empty | no quickstart; `op_table` does not count `cudaMemcpy` time and was still running after 6 min on the 262k-op trace; `pkill -f` matched its own shell |

**C3 (KvikIO mixed reads).** Both arms found the 2,000 POSIX reads under KvikIO's 16 KiB threshold, 2.67× device
bytes from 8 KiB commands, and the 1 MiB reads going direct but staged through cuFile's internal GPU buffer.
**Both also found two things our C3 card never noted:**
- all 200 cuFile reads run on one KvikIO worker thread (`KVIKIO_NTHREADS` default 1);
- about 0.68–0.7 s of the run is cuFile handle registration (consistent with O5).

Both measured the same fix: coalescing plus 8 KvikIO threads, read phase 2.7–2.9× faster, wall time 0.86 → 0.74 s.

| | Nsight + skill pack | GDSight + gds-diag |
|---|---|---|
| time / commands | ~11 min / 32 | ~7.5 min / 20 |
| profiled runs / own code | 6 / ~90 lines | 5 traced / ~90 lines |
| device bytes per class | hand-written matching of ftrace `block_rq` to `pread` calls | `op_table` output directly |
| route of the 1 MiB reads | inferred (no host-to-device copies, device-to-device copies, gdscheck) | P2P mapping per op (`p2p=1`) |
| only this arm reported | device latency per request (`block_rq` issue → complete); breakdown of the handle setup (2 context create/destroy, 1,093 ioctls, a 100 ms usleep) | none beyond the shared findings |
| gaps | no cuFile arguments; no built-in device attribution; skill helper CLI unusable; GDS counters need cuFile 1.16; storage metrics empty | driver-API copies invisible (cuFile and KvikIO do not use cudart); no NVMe completion events; `openat` flags not recorded; gds-diag alone prints "PASS, no warnings" |

Caveat: `rag_mixed.py`'s docstring names the bypass ("silent read-amplification"), and both C3 agents could read it.
The GDSight agent said so and grounded every claim in tool output. C3 is therefore a weaker test of discovery than F5.

**Default Nsight, no options** (`h2h/e35/default_nsys/`). `nsys profile` with its defaults (`cuda,nvtx,osrt,opengl`) on C3
records KvikIO's own NVTX ranges (2,000 "Buffered pread") and 2,200 `pread` OS-runtime calls, without sizes. It records
no cuFile ranges: KvikIO loads the wheel's cuFile 1.13, which honors `profile.nvtx: false`. cuFile 1.20 always emits its
ranges (E32).

**Results.**
1. Cold, both toolsets reached correct diagnoses and measured fixes on both cases, in 6–11 minutes, with 20–32 commands
   and 41–90 lines of own code each. Nsight with NVIDIA's skill pack is a capable GDS analysis setup in practice. My E32
   impression that it "needs expert assembly" is not supported for these cases: the agents assembled it themselves.
2. The differences are in depth and evidence, not in reaching the answer:
   - GDSight gave per-op device attribution and route evidence directly; Nsight agents wrote ftrace matching or inferred
     the route.
   - GDSight's argument capture exposed the VFD's wrong copy kind.
   - Nsight gave CPU-sampling and backtrace context and device latency, which GDSight does not.
3. Tool friction recorded for both:
   - Nsight: its own skill pack's helper is unusable out of the box; its one relevant expert rule excludes the copies
     that mattered.
   - GDSight: no quickstart; `op_table` gaps (copy time, speed on large traces); gds-diag's run-level PASS on C3.

## E36. Screening test: no symptom given

**Setup.** Five workloads in `~/screen/w1..w5`: F5, C3, F4, F2 and a healthy control (KvikIO 4 GiB read, 4 threads, drive
rate). They are stripped of comments and docstrings with neutral names (`workloads/survey/screen/`,
`screen_strip.py`). The answer key (`h2h/e36/ANSWER_KEY.md`) was committed before any run (`073267f`).

Two fresh analysts screened all five with "find any I/O inefficiencies; not every workload necessarily has one":
- Nsight Systems 2026.5.2 with NVIDIA's skill pack;
- GDSight + gds-diag.

Scores and details: `h2h/e36/SCORES.md`.

| | Nsight + skill pack | GDSight + gds-diag |
|---|---|---|
| core items found (of 19) | 18 (missed W2's single cuFile thread) | 19 |
| bonus items (of 5) | 0 | 3 (W1 cache-off trap, W2 staging, W3 cuFile thread) |
| errors / false alarms | 0 | 2 (claimed 1.20 behaves the same but loaded 1.13; called W4's registered reads direct) |
| healthy control | correct | correct |
| time / commands / own code | ~18 min / ~52 / ~140 lines | ~26 min / ~38 / ~90 lines |

**New true findings outside the key.**
- **W4 (Nsight arm, checked).** With registration on, 13,388 × 1 MiB device-to-device staging copies remain
  (13.1 GiB of 14.2 GiB), against 14,523 without. So fastsafetensors' registration costs ~1.5 s and is used for at most
  ~8% of the data; why is not determined. GDSight's `op_table` labels these reads "direct, registered": it classifies
  by buffer range, and the tracer cannot see cuFile's driver-API copies.
- **W2 (Nsight arm).** Lazy pinned bounce-buffer allocation stalls all threads at start; warming saves ~37% of the I/O
  phase.
- **W1 (GDSight arm).** gds-diag's mitigation hint (the chunk cache) is 9× worse when followed literally.

**Result.**
1. Unprompted, both analysts screened correctly, with no false alarm on the control.
2. Neither caught everything.
3. GDSight's arm caught more of the known items and deeper mechanisms (thread, route, cache-off trap) but made two
   wrong claims, one rooted in `op_table`'s classifier.
4. Nsight's arm was faster, made no errors, and its CUDA copy records exposed a registration problem that GDSight
   mislabeled.
5. Each arm found things the other missed. So an analyzer's rules should combine both sources: kernel route and
   per-call arguments from GDSight, CUDA copy and allocation records from Nsight.

## E37. A trace corpus for an analyzer, before the lease ends

**Why.** E36 showed that each toolset catches things the other misses, and that no tool turns either set of records
into a GPU-I/O diagnosis. Building one (nanalyzer, E38) needs a fixed corpus that stays usable after the lease:
the same cases under both tools, as shipped and fixed, plus runs recorded by both tools at once.

**Setup.** `workloads/survey/corpus_capture.sh` (node: `~/corpus/e37`). Every case runs from a cold page cache four
times:
- **base:** untraced, with `LD_DEBUG=libs` recording which libcufile and libcudart the run loads;
- **nsys:** stock Nsight Systems 2026.5.2 with one storage-oriented option set and no backtraces:
  - `--trace=cuda,nvtx,osrt --syscall=process-tree --osrt-file-access=true --cuda-memory-usage=true`;
  - `--ftrace=block_rq_issue/complete, nvme_setup_cmd/complete_rq, dma_map_phys`;
  - a cuFile config with `profile.nvtx=true`;
- **gdsight:** the GDSight tracer (`~/dc-prefix-wheelcudartdmaiter`), with its probe links pointed at the libraries the
  base run loaded;
- **both:** the nsys run executed inside the GDSight tracer, so one run is seen by both tools.

**Cases.**
- The five E36 workloads as shipped, plus their fixes and contrasts:
  - W1: row-shaped chunks, cache off, sec2 driver;
  - W2: coalesced with 8 threads;
  - W3: 0x7 and 0xF;
  - W4: base, no register, no GDS;
  - W5.
- `workloads/survey/nvtx_pipeline.py`, a training-like loop with NVTX regions `epoch > step > {fetch | wait_batch,
  compute}`: serial, prefetch, prefetch hidden by compute, prefetch with 8 KvikIO threads, and 4 KiB reads.
- vLLM engine loads: fastsafetensors, without registration, and safetensors.
- LMCache GDS L1 with 0x7 and 0xF.
- A 4 GiB F5 read for scale.

**Pitfalls.**
1. GDSight's launcher splits the command on whitespace and keeps `printf %q` escapes. A `bash -c "exec …"` command
   failed with status 127, and so did nsys options with commas (`cuda\,nvtx`). Fix: plain-word commands with absolute
   paths; the nsys command goes into a script.
2. W3's process loads two cuFile copies. Detection picked the vllm-venv wheel, so the first W3 GDSight arms saw no
   cuFile calls. A per-case override (CUDA 12.8's 1.13.1) fixed it; W3 was re-captured as `~/corpus/e37w3`.
3. The combined runs align on one timeline: GDSight's clock was 7.5 µs off Nsight's, estimated from 640 matched cuFile
   calls with 361 ns spread (pipe_prefetch).

**Result.** - **Cases recorded:** all 23 cases under all arms (LMCache without the combined arm), 44 Nsight reports with SQLite exports. The two W3 cases' GDSight
  arms were redone with the right library (`~/corpus/e37w3`).
- **Size:** 9.5 GB, 3.0 GB as `tar.zst`.
- **Copies** (sha256-verified):
  - here: `data/liqid07/rescue-e37/` and `data/liqid07/e37/` (git-ignored);
  - the lab server: `gdsight-traces/liqid07/e37/`;
  - all earlier node outputs: `data/liqid07/rescue-20261130/` and the same path on the lab server.
- **Untraced wall times** of the workloads match E36:
  - W3: 0x7 read 1.39 GiB/s; 0xF read 2.51 GiB/s, write 0.94 GiB/s;
  - LMCache round 2: 14.0 s with 0x7, 4.7 s with 0xF (client, under Nsight).
- **vLLM loads:** the Nsight reports hold no CUDA or NVTX records, because vLLM loads in a forked engine process.
  They were re-recorded with `--trace-fork-before-exec=true` (`~/corpus/e37fork`, see E38).

## E38. nanalyzer: does an analyzer over Nsight and GDSight traces reach the analysts' diagnoses?

**Why.** E36's analysts reached most diagnoses with either toolset, but each missed things, made different errors,
and spent 18–26 minutes. The question is whether rules over the recorded data reach the same diagnoses every time,
from either source or both, with no false alarm on a healthy run.

**Tool.** `nanalyzer/` (branch `nanalyzer`, local), C++20.
- **Readers:** Nsight SQLite and GDSight `.pfw.gz`, put on one timeline.
- **Regions:** NVTX ranges as regions (windows, layers, attribution).
- **Stall metrics:** the unoverlapped stall per process and window with an interval method (from the author's work in submission) (exclusive per-layer
  split, busyness of I/O threads, bound B).
- **Operation table:** each cuFile or POSIX-path operation with its kernel route, device requests and staging copies.
- **Rules:** 13, each stating the time it accounts for, gated at 5% of the I/O phase.
- **Commands:** `check` (verdict, JSON), `diff` (two runs), `views` (by region, thread, route, size).
- Design: `nanalyzer/docs/design.md`.

**Development set: the E36 workloads.** The rules were written and corrected while looking at these traces.
- **Core:** 19/19 in each mode (nsight, gdsight, both). W4's "GDS slower than no GDS" item needs the `diff` with the
  recorded `--nogds` run.
- **Bonus:** 1/5 nsight, 2/5 gdsight, 2/5 both. Only the combined run shows W1's wrong copy kind (requested
  device-to-device, executed host-to-device). Only GDSight shows W3's worker thread.
- **False alarms:** none.
- **Fix checks** (`diff` against the fixed run):
  - W1: I/O phase 38.8× shorter;
  - W2: 1.28× shorter, all four problems gone, NO CHANGE;
  - W3: 1.48× shorter;
  - W4 without registration: 1.80× shorter, NO CHANGE (drive-bound).
- Details: `results/survey-p2pdma/nanalyzer/e38/SCORES_E36.md`.

**Correction to our own record (F4 / W3).** On cuFile 1.13 with stream flags 0xF, only the writes return early:
- **writes:** median call 8 µs; 12.7% of device write time falls inside the write calls;
- **reads:** still complete inside the call (all linked DMA before return; 99.3% of device read time inside the read
  calls), but about 2× faster per call.

The E36 key said the calls return early. Both sources agree on this split.

**Held-out cases.** Expectations were committed (7b8f50e) before nanalyzer first ran on them. See `results/survey-p2pdma/nanalyzer/e38/HELDOUT_RESULTS.md`.
- **First batch:**
  - pipe_threads: met in all modes;
  - pipe_small: half met. The stall was found, but the POSIX-path rule missed a process whose reads all bypass GDS.
    Fixed after it was seen.
- **Second batch:**
  - vLLM loads: met with GDSight and with both sources. Not applicable from Nsight alone: the capture lacked fork
    tracing, and nanalyzer said INCONCLUSIVE rather than NO CHANGE.
  - vLLM registration: `diff` of the GDSight traces shows the I/O phase 15.4 → 11.0 s without it.
  - LMCache 0x7: met.
  - LMCache 0xF: not met. Writes were flagged as blocking, and both sources agree that they block in the server.
    The expectation, extrapolated from W3, was wrong; see the F4 note.
  - f5big: met (4.19M copies of 1 KiB).
- **Weaknesses the held-out runs exposed** (fixed afterwards and recorded):
  - GDSight-only copy time was misread when a few large copies (likely memory-mapped files) hold it;
  - `pipeline_stall` fired on a server with negligible kernels;
  - a slow operation lookup.

**Held-out, batches 3 and 4.**
- **Batch 3:** the vLLM loads re-recorded with fork tracing. From Nsight alone they reach the same diagnosis as
  GDSight: registration on the critical path, I/O phase 11.5 → 7.3 s without it.
- **Batch 4:** real applications from earlier cards.
  - InstantTensor: met in all modes (NO CHANGE, drive busy 95%).
  - DALI: met with GDSight and both (its per-file header reads are the top finding); partly met with Nsight (buffer
    registration at 5.4%).
  - DeepSpeed ZeRO-3: not met. CUDA tracing did not take in its process, and `device_bound` counts only the process's
    own read requests, so its libaio write-back is left out and C10's drive-bound step does not show.
- **Batch 5:** write paths and Zarr (Makani's HDF5 GDS output, FastPersist, Zarr GDSStore).
  - Makani: Nsight's view gave a false host-staged alarm. cuFile's brief POSIX steps for unaligned edges were read as
    the route; fixed after it was seen.
  - FastPersist: its GPU → host → GPU copies were found but fell under the gate.
  - Zarr: the one-time driver open was found; GDSStore's one-at-a-time reads were not.
- **Tally after five batches:** 24 met (+1 with a wrong magnitude), 7 partly, 8 not met (2 where the expectation was
  wrong), 6 capture gaps answered INCONCLUSIVE.

**Speed.** Single thread, WSL on the laptop:
- **f5big** (4.2M copies): 9.2M Nsight events read in 32 s; GDSight's 4.3M in 4.4 s, analyzed in 2.3 s after the
  lookup fix, 1.0 GB RSS.
- **Combined f5big:** 19.5M events, 3.2 GB RSS.
- **Other traces:** under 16 s and 0.5 GB.
- **Bottleneck:** reading Nsight's SQLite (about 3.5 µs per row). Nsight's Parquet export (10x smaller and 2.8x faster to produce on the largest E36 report) is
  the next step for large reports.

## E39. Agents optimizing GPU I/O: does GIOmeter help them reach a faster version sooner?

**Why.** E35/E36 asked whether agents *diagnose* GDS problems with Nsight or GDSight. The question here is the step
after: given a task, a contract and a budget, does an agent with GIOmeter reach a faster correct version, sooner and with
more targeted changes, than agents with the raw tools? Plan written and committed before any result
(`e39/PLAN.md`, `bfd6ed2`), with amendments recorded as they happened.

**Arms** (fresh Opus 5.5 subagents, one toolset each, ssh to liqid07):

| arm | tools |
|---|---|
| N | Nsight Systems 2026.5.2 + NVIDIA's skill pack (told to read it first), online docs |
| G | GDSight tracer + `op_table.py` + gds-diag (incl. runtime-check), script headers as docs |
| NG | N + G, no GIOmeter |
| M | NG + GIOmeter (told to read its README first; its source off limits) |

M vs NG isolates what GIOmeter adds. No arm without tools (budget).

**Tasks** (`~/e39/tasks`; data read-only on `/mnt/nvme1/e39`), each printing `RESULT time_s=… ok=…`:
- **kv:** KvikIO loader, 200 × 1 MiB blocks + 2000 × 3 KiB rows (64 KiB stride) from a 1.25 GiB random file into two
  GPU arrays; SHA-256 of both arrays checked. Baseline 0.87-0.88 s.
- **h5:** HDF5 2.3 + GDS VFD reader of a 256 MiB chunked (256×256) 2-D float dataset into cudaMalloc memory; every value
  checked. The input file must be read as is (no rechunking). Baseline 3.75 s.

Both derive from E36's W2 (C3) and W1 (F5): GIOmeter's rules were developed on those workloads, so M has a home
advantage here. Generality of the rules is E38's held-out evidence, not this experiment.

**Protocol.**
- 8 agents per round (2 tasks × 4 arms) ran concurrently. Every GPU/drive command went through a per-agent `gpurun`
  (flock) that logged lock waits; `bench DIR N` (cold cache, under the lock) was the official measure for agents and me.
- Budget about 30 min or 80 commands, lock waits excluded; stopping early with a good result counted in an agent's favour.
- My evaluation: every final version, 5 cold runs, interleaved across all versions and the baselines; the contract
  checked by reading the code. Scoring rule for the timed region (stated in the briefs from round 3 on): before the
  timer only imports, the output GPU allocation, and for h5 the file/dataset open including the cuFile driver and handle
  open. Round-1/2 versions that set up more before their timer were re-timed with that setup counted (`e39/strict/`).
- **E39a** = rounds 1-3. **E39b** = rounds 4-6, identical round-3 briefs, after extending GDSight's capture (below).

**The capture extension between E39a and E39b** (at the user's direction; datacrumbs `ab40389`, GDSight `49446e5`,
GIOmeter `6f35a2f` on branch `gdsight-vector-io`, GIOmeter regression 35/35). E39a agents kept hitting one gap:
- Python's `os.preadv` (glibc `preadv`/`preadv2`) reached GDSight only as sys_io `preadv2` events without offset or
  file, so `op_table` and GIOmeter could not attribute them; POSIX-only variants came out "unattributed".
- sys_io keyed its fd→file map by thread, so reads from worker threads lost their file.
- `fread`/`fwrite` were not probed.

Changes: libc uprobes `libc_preadv`, `libc_preadv2`, `libc_pwritev`, `libc_pwritev2` (offset, size summed from the
iovec array, buffer) and `fread`, `fwrite` (size, no offset); the sys_io fd map keyed by process. `op_table` treats the
`libc_preadv*` calls as POSIX operations; GIOmeter treats the `libc_*` vector calls as operations and now also analyses
processes whose data I/O is all POSIX. Check on a preadv-based loader: `op_table` attributed 2199 of 2203 NVMe commands
by address (before: none); GIOmeter saw 2200 `libc_preadv2` operations on 32 threads (before: "no cuFile data calls or
library POSIX reads/writes found"). The names carry a `libc_` prefix because the datacrumbs probe generator drops names
that another plugin already uses (the first build named them `fread`/`fwrite`). Known noise: the tracer's own shutdown
tooling issues about 19,000 tiny `fwrite` calls in its process group after the application exits.

**Results** (my interleaved evaluation; strict = timed-region rule applied; every data check passed; times in seconds,
median of 3 reps, range in brackets):

| task | arm | E39a strict | E39b | E39b wall min (median) | E39b tool calls (median) |
|---|---|---|---|---|---|
| kv | N | 0.0842 [0.0815-0.0929] | 0.0857 [0.0856-0.0885] | 17.3 | 24 |
| kv | G | 0.0839 [0.0816-0.0915] | 0.0889 [0.0878-0.0902] | 15.9 | 33 |
| kv | NG | 0.0921 [0.0883-0.0951] | 0.0964 [0.0889-0.0988] | 16.1 | 30 |
| kv | M | 0.0990 [0.0853-0.1377] | 0.0879 [0.0856-0.0885] | 17.8 | 24 |
| h5 | N | 0.0978 [0.0935-0.2541] | 0.0918 [0.0898-0.0924] | 11.7 | 23 |
| h5 | G | 0.0916 [0.0895-0.0916] | 0.0926 [0.0916-0.0927] | 14.0 | 26 |
| h5 | NG | 0.1583 [0.1017-0.1623] | 0.0910 [0.0895-0.0912] | 14.8 | 25 |
| h5 | M | 0.0970 [0.0916-0.0971] | 0.0914 [0.0892-0.0915] | 14.5 | 21 |

Baselines in the same evaluations: kv 0.880 / 0.866 s, h5 3.760 / 3.755 s. Per-agent numbers: `e39/SCORES_E39a.txt`,
`e39/SCORES_E39b.txt`; agent wall time, tool calls and context: `e39/agent_stats.tsv`; lock waits: `e39/lockstats.tsv`.

**What the agents did.** Every agent found the dominant cause from its first capture, whatever its tools:
- **h5:** HDF5 copies each 256×256 chunk to the GPU one 1 KiB row at a time (262,144 `cudaMemcpy`, 2.7-4.1 s of 3.75 s).
  Seen as Nsight `cuda_api_sum`, as a count of GDSight's `cudaMemcpy` events, or as GIOmeter's `small_copies` finding.
  All 24 h5 agents converged on the same design: `H5Dchunk_iter`, large `cuFileRead`s of the chunk span into a GPU
  staging buffer, per-chunk 2-D copies or a kernel, no buffer registration (registering 256 MiB costs about 70 ms), and
  copies overlapped with the reads. The best versions sit at the drive's rate (about 0.089 s for 256 MiB).
- **kv:** the cuFile driver open and handle registration (0.66-0.78 s) inside the timed region. Seen as KvikIO's NVTX
  ranges in Nsight (`register_handle`), as GDSight's `cuFileHandleRegister` span, or as GIOmeter's `setup_cost`. All
  24 kv agents dropped GDS for POSIX `O_DIRECT` reads into pageable buffers (pinned allocation costs about 0.6 ms/MiB)
  with 16-32 threads, ending at about 0.085-0.10 s against a device floor of about 0.072 s.

**Findings.**
1. **No arm reached a faster version or finished sooner, beyond rep-to-rep spread.** Both tasks have one dominant,
   easy-to-see cause, and every toolset showed it in the first capture. After the fix all versions run at or near the
   drive's rate, so the outcome has a ceiling. On tasks like these the hypothesis "GIOmeter lets agents finish faster
   with better results" is not supported.
2. **Where GIOmeter helped:**
   - **Fewer steps on h5, in E39b only:** M agents used the fewest tool calls there in E39b (median 21 vs 23-26), but
     not in E39a (31 vs 24-32), so this is not consistent. M-h5-4 was the shortest single run of the study (9.9 min,
     15 tool calls).
   - **A principled stop:** the device ceiling with `--device-rate` (NO CHANGE with "at most 1.09x left") was the stop
     signal the agents cited, while other arms inferred the ceiling from the brief or `dd`.
   - **Route evidence the other arms lacked:** three N agents could not tell from Nsight alone whether cuFile used
     P2PDMA or a compatibility path; one misread it as compatibility mode. M and G agents read the route directly
     (P2P mappings, `direct_staged`).
   - **Guided steps past the main fix:** `buffer_registration` and `staged_through_cufile` predicted that registration
     would not pay off; on its re-trace, M-h5-6 saw 2.85 ms of metadata reads ahead of the data reads and overlapped them.
3. **Where GIOmeter fell short** (left unchanged in E39b on purpose, so the rerun differed only in capture):
   - **No copy-tail rule:** in E39a two M-h5 agents stopped on NO CHANGE before overlapping the copies with the reads
     (about 7 ms). No rule covers a copy tail after the last read, and later M agents found it with their own timers.
   - **Wrong process in `diff`:** `diff` picked another process in a trace that held two.
   - **Metadata reads in `small_cufile_calls`:** the rule counted HDF5's small index reads together with the large data
     reads (twice).
   - **Window not tied to the program's timer:** GIOmeter's I/O-phase window cannot be tied to a program's own timed
     region, so post-timer copies (the SHA check) entered `small_copies`.
   - **Combined-input process gap:** in one combined capture `ops` printed nothing and `device_bound` reported "0.0%
     issued by this process".
4. **Capture extension (E39a→E39b).** It made POSIX-only versions visible: G and NG agents in E39b used `op_table` on
   their final versions (2199 POSIX operations attributed, exact device bytes), and M agents got NO CHANGE verdicts
   with the drive's busy share on them. It did not change outcomes, which were already at the ceiling. The E39a→E39b
   change in strict medians for NG-h5 and M-kv comes mostly from the timed-region rule being stated in the brief.
   Remaining capture gaps:
   - CuPy loads its own CUDA runtime, which GDSight's runtime probes do not cover, so its copies and pinned allocations
     are missing.
   - No event marks a program's timed region.
   - NVMe completions are not recorded (only `nvme_setup_cmd`), so queue depth over time is not visible.
   - The cuFile driver open (0.7 s) cannot be broken down.
5. **Nsight's skill pack** was unusable on every N/NG agent (its CLI needs duckdb, pyarrow, pandas; installing was not
   allowed). They all fell back to `nsys stats` and their own SQL; KvikIO's own NVTX ranges did the most work for them.
   gds-diag rated 1-3 when used: once GDS was dropped it had nothing to check; on h5 its runtime-check confirmed P2PDMA.

**Validity.**
- **Two agents saw other agents' material** and both say they adopted nothing:
  - G-kv-1 read about 45 lines of another agent's loader in the shared local scratchpad.
  - G-kv-6 printed fragments of other agents' task outputs (RESULT lines, sweeps) through a wildcard.
  Subagents share the parent session's scratch area; from round 2 the briefs required all files to stay on the node.
- **Lock waits** were 300-1,200 s per agent and overlap with the agents' own work, so wall time includes them. They
  were equal across the arms of a round.
- **One cause per task:** both tasks have a single dominant cause. A test of whether GIOmeter helps on harder cases
  needs tasks with several interacting causes or a misleading symptom.
- **Home advantage:** GIOmeter's rules were developed on these workloads (see above), and it still did not lead.
- **Same model in every arm:** convergence on the same design (and the same end-of-file bug) is a property of the
  model, not of the tools.

**Data.** Results in `e39/` (plan, agent map, scores, evaluation runs, strict copies). The node's `~/e39` (task copies,
all 48 workspaces with logs, finals, traces and profiles), the tracer's generated probe data and `op_table.py`:
`data/liqid07/e39/e39-node.tar.zst` (602 MB, sha256 `01956c68…`) and on the lab server
`gdsight-traces/liqid07/e39/` with `kv.dat` (sha256 `1e7eb7e4…`). The 48 agent transcripts:
`data/liqid07/e39/transcripts/`.
