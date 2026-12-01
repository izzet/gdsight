# Survey findings ledger

One card per candidate finding. A candidate becomes a finding only when all four checks pass:

- **True:** holds in every rep, and a count that does not come from GDSight agrees (strace by destination
  buffer, block-device sectors, nvidia-fs counters, ftrace). Fixes are measured before and after.
- **Novel:** not documented by the library or by NVIDIA (docs, release notes, issues checked and cited).
- **Not obvious:** not something a careful user would expect from the settings they chose.
- **Needs GDSight:** what runtime-check and the usual observers report on the same run is recorded; the
  finding needs per-operation attribution to be seen or confirmed.

Node: Chameleon `liqid07` (A100-PCIE-40GB, Samsung MZ1LB3T8HMLA, ext4 `data=ordered`), driver 570.211.01,
CUDA 12.8.2, cuFile 1.13.1.3 (system and `nvidia-cufile-cu12` wheel), PCI P2PDMA transport; nvidia-fs runs
use a copy of `cufile.json` with `use_pci_p2pdma: false` via `CUFILE_ENV_PATH_JSON`.

---

## F1 (withdrawn). "KvikIO's default read is staged through one 1 MiB cuFile buffer, costing 2.9x"

**Withdrawn on the True check.** The mechanism is real: with an unregistered buffer, GDSight shows each
4 MiB `cuFileRead` as four serial 1 MiB nested preads into one cuFile-owned buffer (one distinct address
for all 1,024), against one 4 MiB read at 256 distinct addresses when registered; op p50 2,184 µs vs
1,581 µs. The 2.9x throughput gap was not: the first version of `kvikio_read.py` timed the cuFile driver
start-up (~0.7 s) inside the unregistered read, while the registered run started the driver inside
`memory_register`, before the timer. Data from that version is kept as `kvikio/kvikio_sweep.timer-bug.jsonl`.
GDSight's per-op durations were not affected (they time each `cuFileRead`), and they gave ~1.4x, not 2.9x.

Corrected (driver started before timing in every run; 1 GiB, 3 reps):

| threads | P2PDMA unregistered | registered, read only | registered incl. registration | nvidia-fs unregistered | registered incl. registration |
|--:|---|---|---|---|---|
| 1 (KvikIO default) | 1.83 | 2.44–2.45 (1.34x) | 1.64 (0.90x) | 1.74–1.77 | 2.33–2.35 (1.33x) |
| 4 / 8 / 16 | 2.87–2.93 | 2.89–2.94 (1.00x) | 1.83–1.85 (0.63x) | 2.88–2.92 | 2.76–2.80 (0.95x) |

With 4 or more threads the staged path reaches the drive limit, so there is no finding. KvikIO documents
its default of one thread, and cuFile documents the staging and the extra copy (API guide 2.3). Data:
`kvikio/kvikio_sweep.jsonl`.

## O1 (observation; root cause in F2). Registering a buffer costs ~13x more on P2PDMA

`cuFileBufRegister` time (KvikIO `memory_register`, after the driver is started), 3 reps:

| buffer | P2PDMA | nvidia-fs |
|--:|--:|--:|
| 4 MiB | 1.5 ms | 1.2 ms |
| 16 MiB | 7.9 ms | 6.4 ms |
| 64 MiB | 24 ms | 13 ms |
| 256 MiB | 59–60 ms | 13 ms |
| 1 GiB | 200.7–200.8 ms | 15.4–16.4 ms |

On P2PDMA the cost grows with the buffer (~0.2 ms/MiB); on nvidia-fs it levels off near 15 ms. As a
result NVIDIA's guidance to read a large buffer filled once without registering it (best-practices
guide 2.3) holds on P2PDMA (registering loses at 16 MiB–1 GiB, 0.74–0.90x) but not on nvidia-fs at
256 MiB and above (1.17–1.28x, one thread). No NVIDIA document found states a transport-dependent
registration cost. Any profiler shows the call time, so this is credited as an observation, not to
GDSight. Data: `kvikio/kvikio_regcost.jsonl`.

## F2 (candidate, strongest). On P2PDMA, registering a GPU buffer maps it into the process one 4 KiB page at a time under two write locks; vLLM's GDS weight loading pays it on the critical path

**Mechanism (driver 570.211.01, kernel 6.8.0-1051).** On the P2PDMA transport `cuFileBufRegister` makes one
`mmap` through libcuda (96% of user samples). The kernel time is all in nvidia-uvm's device-P2P mapping:
`do_mmap` -> `uvm_mmap` -> `uvm_va_range_device_p2p_map_cpu` -> `vm_insert_page` -> `insert_page_into_pte_locked`
(bpftrace on-CPU profile, `registration/reg_profile_p2pdma.txt`). The function loops over the buffer and calls
`vm_insert_page` for every 4 KiB page (`registration/nvidia-uvm-570.211.01_uvm_va_range_device_p2p_map_cpu.c.txt`),
while the kernel holds the process's `mmap_lock` for write and `uvm_mmap` holds the process's UVM VA-space
lock for write (`uvm_va_space_down_write`, `nvidia-uvm/uvm.c`). A 4 GiB buffer is 1,048,576 calls in 0.82 s,
~0.78 µs per page, ~0.2 ms per MiB. On nvidia-fs the same 4 GiB registration takes 0.03 s: `nvfs_ioctl` ->
`nvidia_p2p_get_pages_persistent` on the GPU's 64 KiB pages and a small shadow-page `mmap`, with no CPU mapping
of the GPU memory (`registration/reg_profile_nvfs.txt`). The CPU mapping is what lets cuFile issue its
direct reads as `O_DIRECT` `pread`s into GPU memory on P2PDMA; those preads target a different virtual
address than the application's buffer (seen in every P2PDMA trace).

`cuFileBufRegister` cost (KvikIO `memory_register`, cuFile driver already started, 3 reps; O1):

| buffer | P2PDMA | nvidia-fs |
|--:|--:|--:|
| 4 MiB | 1.5 ms | 1.2 ms |
| 64 MiB | 24 ms | 13 ms |
| 256 MiB | 59–60 ms | 13 ms |
| 1 GiB | 200.7–200.8 ms | 15.4–16.4 ms |
| 4 GiB | 0.75–0.82 s | 0.03 s |

**Effect on vLLM.** fastsafetensors 0.5.0 registers each shard's buffer by default
(`copy_files_to_device(use_buf_register=True)`), and vLLM's `--load-format fastsafetensors` (single GPU, the
only case where it uses GDS) goes through `ParallelLoader`, which keeps that default and exposes no way to
change it.

Real vLLM engine (vLLM 0.32.0+cu129, PyTorch 2.13.0+cu129, wheel libcufile 1.14.1.1;
`LLM(model=..., load_format=..., enforce_eager=True)`, Qwen2.5 configs and tokenizers with synthetic weights
in the same tensor layout; vLLM's own "Loading weights took"; cold cache; `vllm/vllm_sweep.jsonl`,
`vllm/vllm14b_sweep.jsonl`). "Registration off" changes only the default of `use_buf_register`
(`workloads/survey/no_register/sitecustomize.py`).

| vLLM "Loading weights took" | P2PDMA | nvidia-fs |
|---|---|---|
| 7B (15.2 GB, 4 shards), fastsafetensors as shipped | **7.93–8.15 s** | 5.42–5.43 s |
| 7B, registration off | **5.60–5.64 s** | 5.35–5.36 s |
| 7B, safetensors (no GDS) | 7.44–7.47 s | 7.44 s |
| 14B (29.5 GB, 8 shards), as shipped | **13.52–13.56 s** | 10.44–10.48 s |
| 14B, registration off | **10.60–10.64 s** | 10.38–10.39 s |
| 14B, safetensors (no GDS) | 14.44–14.46 s | 14.45–14.47 s |

Against vLLM's non-GDS loader the GDS loader on P2PDMA is 7% slower (7B) or 6% faster (14B) as shipped, and
25–27% faster with registration off, the same gain it has on nvidia-fs.

**Where the time goes, untraced** (vLLM's `ParallelLoader` call, 7B; block tracepoints plus a probe on the
registering call only; `registration/devrate_fstp_*.txt`): the load spans 6.5 s on the drive with
registration and 4.9 s without. With registration the drive is idle for 1.6 s, 1.3 s of it during the
first and last shards' registrations, which block their shard's reads entirely. The second and third
registrations overlap reads of the previous shard, and those reads run at full speed (device latency during
registration 2–4 ms, the same mode as outside it; `registration/fst_nvmelat.txt`).

**Correction.** An earlier version of this card said reads overlapping a registration slow about tenfold.
That was an artifact of tracing with uprobes; see F3. Untraced, they do not slow.

**Checks.**
- True: ✓ 3 reps (2 for 14B) per arm; real vLLM engine, loader-level runs and untraced block-layer rates
  agree; the code path is read from the driver source and seen in the kernel profile.
- Novel: ✓ so far. Not in fastsafetensors' or vLLM's docs and issues, or the GDS release notes, known
  issues and known limitations. NVIDIA's best-practices guide calls registration costly in general; it does
  not say the cost is per 4 KiB page, grows with the buffer, or depends on the transport.
- Not obvious: ✓ the same code is fine on nvidia-fs; the cost comes from a kernel mapping loop three layers
  below the library that triggers it.
- Needs GDSight: partly. A profiler shows a long `cuFileBufRegister`; tying each read to the registration
  that covers it shows which shards' reads it blocks. The root cause came from kernel profiling (bpftrace)
  and the driver source, not from GDSight's attribution; the driver patch confirms it.

**A driver patch, measured.** `workloads/survey/patch_uvm_batch.py` changes only
`uvm_va_range_device_p2p_map_cpu` in nvidia-uvm 570.211.01 to insert the pages with `vm_insert_pages` in
batches of 512 (one page-table lock per batch instead of per page; `registration/uvm_batch.patch`, 59 lines).
Built against the running kernel and swapped in with `rmmod`/`insmod` (GPU idle), then the stock module
restored with `modprobe` and re-verified. Data read through GDS into a registered buffer matched a CPU read
of the same 2 GiB (same SHA-256) with both modules; no kernel warnings.

| P2PDMA, 3 reps | stock nvidia-uvm | batched (`vm_insert_pages`) |
|---|---|---|
| register 1 GiB | 0.196–0.201 s | **0.098–0.101 s** |
| register 4 GiB | 0.749–0.757 s | **0.359–0.360 s** |
| vLLM 7B "Loading weights took", fastsafetensors as shipped | 7.93–8.15 s | **6.87–6.92 s** |
| vLLM 7B, registration off | 5.60–5.64 s | 5.59–5.64 s |

Batching halves the registration and recovers about half of vLLM's penalty. What remains is per-page work
that mapping struct pages one by one requires: the page reference and reverse mapping
(`folio_add_file_rmap_ptes`), memory-counter updates (`percpu_counter_add_batch`) and the PTE write
(`registration/reg_profile_batch.txt`). Removing it needs a different design: not building the whole CPU
mapping at registration (map on first use by the I/O path), map in larger units, or reuse mappings across
registrations of the same memory.

**It reaches NIXL too.** NIXL's `GDS_MT` backend (the GDS path ModelExpress documents for local checkpoints)
registers through cuFile: `register_memory` of a 4 GiB CUDA tensor takes 0.752–0.753 s on P2PDMA and
0.034 s on nvidia-fs (nixl-cu12 1.5.2, 2 reps; a 1 GiB read into it then runs at 2.9 GiB/s with matching
bytes; `registration/nixl_reg.jsonl`). The plain `GDS` backend failed a single 1 GiB transfer
(`NIXL_ERR_BACKEND`), not investigated.

**What could fix it.** In nvidia-uvm: batch the loop (measured above), or stop populating the whole CPU
mapping at `mmap`; and avoid holding the VA-space and `mmap_lock` write locks for the whole loop. In fastsafetensors: skip
registration on P2PDMA (`use_buf_register=False` costs nothing measurable on either transport here), or
register the next shard off the critical path. In vLLM: expose the setting.

**A loader that avoids it already exists** (C12, `EXPERIMENTS.md` E12): vLLM's `--load-format instanttensor` with
its CUFILE backend registers one fixed 1 GiB staging buffer and loads the same 7B checkpoint in 5.9 s on P2PDMA
(5.4 s on nvidia-fs), against 7.9 s for fastsafetensors: the registration cost stays constant instead of growing
with the model.

**Not tested.** More than one GPU, faster storage (where the same registration is a larger share of the
load), IOMMU on, a driver newer than 570.211.01 (vLLM 0.34 needs CUDA 13 and a newer driver).

**On the current stack** (`EXPERIMENTS.md` E21): F2 is unchanged on driver 615.71.09. Registering 4 GiB takes
0.741–0.744 s on P2PDMA against 0.027 s on nvidia-fs. vLLM 7B loads in 7.97–8.02 s as shipped, 5.60–5.62 s with
registration off, and 5.43 s on nvidia-fs. The 615 source still maps one page per `vm_insert_page` call
(`nvidia-uvm/uvm_va_range_device_p2p.c:601`).

**On kernel 7.0** (E26, E28, E30; driver 620.70.10): registering 4 GiB takes 0.88–0.90 s (0.71–0.72 s on
6.8.0-1068). It is the same per-page loop, but each page costs ~20% more CPU: `vm_insert_page` goes through an extra
`insert_page` layer and `set_ptes`. Buffered reads got faster on 7.0, so on P2PDMA fastsafetensors as shipped is now
slower than vLLM's non-GDS loader: vLLM 0.32 8.66–8.73 s, vLLM 0.34 8.26–8.28 s, against 6.6 s for safetensors and
5.5–5.6 s with registration off. On the newest stack the default GDS path is the slowest way to load the model.

**Data.** `fastsafetensors/`, `vllm/`, `registration/`, `stack620k70/`.

*E36 (2026-11-30): with registration on, fastsafetensors' load still makes 13,388 of 14,523 one-MiB cuFile staging copies (Nsight CUPTI, `cuMemcpyPeerAsync`), so the ~1.5 s registration is used for at most ~8% of the data. Why is not determined.*

## F3 (GDSight limitation). Uprobe tracing inflates the cost of a P2PDMA registration about tenfold on this kernel

While a registration holds `mmap_lock` for write (F2), every uprobe hit in the process waits for it: on
kernel 6.8 the uprobe handler takes `mmap_lock` for read to find the probed code (`find_active_uprobe`;
see below for newer kernels). GDSight's cuFile plugin probes `cuFileRead` and libc `pread`, so in a
traced run every reader stalls until the registration ends.

| KvikIO reader (4 threads) while another thread registers 4 GiB, 3 reps | reader during registration | otherwise |
|---|---|---|
| untraced | 2.88 GiB/s | 2.87 GiB/s |
| under the GDSight tracer | **0.19 GiB/s** | 2.53 GiB/s |

Off-CPU stacks of the traced run during registration: 5.4 s (thread time) in `rwsem_down_read_slowpath` <
`down_read` < `find_active_uprobe`, and 44 s in user-space waits behind those threads
(`registration/regstall_traced_offcpu.txt`); untraced, waits on `mmap_lock` total 2.5 ms
(`registration/fst_offcpu.txt`). The traced vLLM load took 9.25 s against 7.9–8.2 s untraced with
registration, and 5.67 s against 5.6 s without. So GDSight's timelines overstate how much reads slow during
a P2PDMA registration; the registration windows themselves, and
the shards they block, are right. Tracers built on uprobes (bpftrace included) share this.

**Newer kernels do not remove it** (checked 2026-11-29 against Linux master, `kernel/events/uprobes.c` and
`include/linux/mmap_lock.h`). The speculative lockless uprobe lookup added upstream in late 2024
(`find_active_uprobe_speculative`) gives up when `mmap_lock` is write-locked: `mmap_lock_speculate_try_begin` says
"don't bother with the speculative path if mmap_lock is already write-locked and take the slow path, which takes
the lock". A P2PDMA registration holds it for write for the whole mapping loop (F2), so every probe hit still waits.
An earlier version of this card said lock-free lookup in later kernels fixes this; that was wrong. **Measured on
kernel 7.0.0-1025** (`EXPERIMENTS.md` E29): a traced reader gets 0.30 GiB/s during a registration, against 2.54–2.74
GiB/s untraced (3 reps), so F3 holds on the newest kernel. No change has been made to GDSight for this yet.

## C1 (confirmation). PyTorch `GdsFile` on a safetensors checkpoint: healthy unregistered; registering per tensor costs what the docs warn

`torch.cuda.gds.GdsFile.load_storage` once per tensor at its safetensors offset (339 tensors, 15.2 GB, none
of the offsets 4 KiB aligned), PyTorch 2.11.0+cu128, 3 reps:

| | unregistered | `gds_register_buffer` per tensor |
|---|---|---|
| P2PDMA | 4.95–4.98 s (2.85–2.86 GiB/s) | 9.06–9.08 s (1.56–1.57 GiB/s) |
| nvidia-fs | 4.99 s (2.84 GiB/s) | 6.49–6.52 s (2.18–2.19 GiB/s) |

GDSight (shard 1): 82 `cuFileRead`, all direct and staged; cuFile splits each large unaligned read across
four threads (the caller and three workers, `max_request_parallelism: 4`), each issuing 4 KiB-aligned
1 MiB reads into its own staging buffer; device bytes 1.00x the request; 3 of 3,917 commands ambiguous.
The unregistered load runs at the drive limit, so there is nothing to fix. PyTorch's tutorial suggests
registration only for storages "saved or loaded to repeatedly" and its code does not register; NVIDIA
advises against registering one-time buffers. The registered cost is consistent with O1 (larger on
P2PDMA). The tutorial's "GPUDirect Storage requires a storage alignment of 4KB" is stronger than what
was measured here: fully unaligned offsets load at the drive limit through cuFile's parallel staging.
Data: `pytorch/`.

## C2 (confirmation). cuDF `read_parquet` does not use GDS by default; turning it on changes nothing measurable here

cuDF 26.10.02, 3.99 GB Parquet (64 row groups x 14 columns, chunks 0.5–8.7 MiB, no chunk 4 KiB aligned).
During a read libcudf puts KvikIO in compatibility mode (`compat_mode` 1) unless `KVIKIO_COMPAT_MODE` is
set; importing cuDF alone leaves KvikIO at AUTO. 3 reps: default 1.40–1.63 s, `KVIKIO_COMPAT_MODE=OFF`
1.38–1.42 s, AUTO 1.39 s, ON 1.42 s; P2PDMA and nvidia-fs the same. GDSight: with compat off, all 953
reads (4 MiB KvikIO tasks over 4 threads) are direct and staged, device bytes 1.00x; with compat on, all
953 are POSIX, 1.00x. Every run is uniform (all direct or all POSIX), so runtime-check's run-level
verdict is enough; the drive limit (~2.7 GiB/s on this file) hides any path difference. Host CPU cost of
the POSIX path not measured. cuDF's I/O documentation pages were unreachable (404), so whether the default
is documented is open. Data: `cudf/`.

## C3 (confirmation). The paper's KvikIO case holds on P2PDMA, and runtime-check cannot see it

`workloads/rag_mixed.py` (200 x 1 MiB + 2,000 x 3 KiB reads, 8 threads, KvikIO 26.10 with its default
16 KiB GDS threshold), wheel tracer, P2PDMA.

| | baseline | coalesce small reads to 64 KiB |
|---|---|---|
| GDSight: cuFile direct ops (device/requested) | 200 x 1 MiB (1.00x) | 294 (1.00x) |
| GDSight: POSIX ops bypassing cuFile | **2,000 x 3 KiB, 2.67x at the device (8 KiB commands)** | 0 |
| corr_id (time basis) on the small reads | 0% correct, 82% billed to a 1 MiB op | 100% correct |
| runtime-check `--kernel-trace` | PASS "Direct GDS in this run" (200 P2P maps, 2,926 `filemap_read`) | PASS (294 maps, 926 `filemap_read`) |

Matches the paper's nvidia-fs numbers (2.67x, 91% of ops bypassed). On P2PDMA the classification needs
`op_table.py`'s rule that a pread nested in a cuFileRead is part of it; the POSIX reads here are outside
any cuFileRead. runtime-check passes both runs; per-op attribution names the 2,000 reads, the cause
(below the GDS threshold), the cost, and that the fix moves exactly them onto the direct path.
*Revised by H1 (E32): Nsight Systems also names the 2,000 reads (KvikIO's NVTX ranges), and its ftrace records joined
to them give the same 15.62 MiB / 2.67×; what GDSight adds is doing that join itself.*
Data: `kvikio-ragmix/`.

## C4 (confirmation). The paper's NIXL case holds on P2PDMA

`workloads/nixl_gds_kv.py` (200 x 1 MiB pages + 2,000 x 2,560 B KV entries at a 3,072 B in-page offset,
batches of 64), nixl-cu12 1.5.2 (GDS plugin, system libcufile), P2PDMA tracer. All 2,200 batch entries
are direct (2,200 `pci_p2pdma_map_segment`). Scatter layout: class B amplifies **3.20x** at the device
(each 2,560 B entry spans two 4 KiB pages, one 8 KiB command), class A 1.00x, aggregate 1.05x; corr_id
on class B 6% correct (async batches). Packed layout: 1.00x for both, useful goodput 1.65 -> 2.59 GiB/s.
Same conclusion as the paper's nvidia-fs result. Data: `nixl/`.

## O2 (observation, cause partly explained). DALI's GPU numpy reader leaves the drive idle 19–25% of an epoch

DALI 2.4.0, `fn.readers.numpy(device="gpu")`, 2,048 x 2 MiB float32 `.npy` files (4.0 GiB), cold cache.
Throughput 2.21–2.38 GiB/s against a 2.9 GiB/s drive, for every setting tried (3 reps each): threads
4/8/16, batch 16/64, pipeline `prefetch_queue_depth` 2/4/8, reader `prefetch_queue_depth` 1/2/4.

GDSight (P2PDMA tracer): per file, one `cuFileHandleRegister`, two opens, POSIX header reads (10 B and
118 B), then a 2 MiB `cuFileRead` at offset 0 and a separate 128 B `cuFileRead` for the tail the header
pushes past 2 MiB (each with its own P2P mapping); device bytes 1.025x. With no data read in flight:
24.5% of the read span at the default 4 threads / batch 16, 19.4% at 16 / 64 (39 gaps ~ one per batch,
p50 4.2 ms); 2.9 x (1 − 0.194) = 2.34 GiB/s matches the measured 2.36. During the gaps the reader opens,
registers and parses the headers of the next batch (all 2,112 header reads and 1,984 cold 16 KiB
readahead commands fall in them). Pre-loading the headers into the page cache recovers 2.5–6%. The traced
setup calls cover only 112 of the 337 ms of gaps; the rest is outside any traced I/O call (DALI's own
per-batch work), so the cause is only partly attributed. Data: `dali/`.

## O3 (observation). NVIDIA's recommended way to see the data path, cuFile statistics, has four limits on this stack

NVIDIA's GDS Python blog (Oct 22, 2026) tells users to determine the data path from cuFile per-process
statistics (`CUFILE_STATS_LEVEL=3`, then `gds_stats -p PID -l 3`) and to read the `nvfs` and `posix`
counters. On this stack (cuFile 1.13.1.3, toolkit and wheel copies):

1. **Enabling statistics crashes Python processes at exit.** With `profile.cufile_stats` at 1 or 3, every
   Python process that used cuFile exits with SIGSEGV (exit 139): KvikIO (minimal read), PyTorch `GdsFile`,
   DALI (toolkit libcufile), on both transports. With statistics off they exit 0, and the C tool `gdsio`
   exits 0 at every level. gdb: `exit` -> `ld.so` destructors -> `libcufile.so.0` -> call through 0x30.
   No report found in the KvikIO, MagnumIO, PyTorch or DALI issue trackers.
2. **Counts lag.** Read 0.2 s after a 1 GiB KvikIO read finished: `n=239`–`241` of 256 ops (956–964 MiB);
   after 3 s: 256 (1,024 MiB). The global `Read: ok` is exactly twice the per-GPU `n` (512 vs 256).
3. **No path field before GDS 1.17.** The per-GPU line here has `n`, `posix`, `unalign`, but no `nvfs`
   counter, so "direct vs bounced" cannot be read from it; on P2PDMA the nvidia-fs counters read 0 anyway.
4. **Blind to reads that never reach cuFile.** KvikIO sends reads under its 16 KiB threshold straight to
   POSIX; the blog notes that "cuFile does not record the operation". C3's 2,000 bypassed reads are of
   this kind. For the 8-thread C3 run `gds_stats` could not read the statistics at all ("version
   mismatch ... found version: 0").

The CUFILE_STATS_LEVEL variable the blog uses is not read by cuFile 1.13 (only `profile.cufile_stats` in
`cufile.json`). GDSight and runtime-check observe from outside the process, so none of the four applies to
them. Data: `cufile-stats/`.

## F4 (candidate, strong; partly fixed in cuFile 1.20, unannounced). cuFile's stream "async" API blocks until the I/O is done unless all four stream flags are set; LMCache's GDS KV tier runs slower than recomputing because of it

**Setting.** KV-cache offload to local SSD is the main storage use NVIDIA describes for inference (Dynamo
KVBM, LMCache, BlueField-4 CMX). LMCache 0.5.8 (built from source for CUDA 12, PyTorch 2.13+cu129) runs as an
MP server with a GDS L1 tier (`--gds-l1-path`, a 16 GiB slab file on the NVMe, `O_DIRECT`), serving vLLM
0.32 through `LMCacheMPConnector`. Workload (`workloads/survey/vllm_kv.py`): 16 prompts of 8,000 tokens sent
twice, 1 output token, vLLM's own prefix cache off, so round 2 can only reuse KV from LMCache. KV per 256-token
chunk: 14 MiB (7B layout). The server's GDS I/O goes through the CUDA toolkit libcufile 1.13.1 (bpftrace
call counts per library copy; the process also maps PyTorch's wheel libcufile 1.14.1.1).

| 16 x 8,000 tokens, P2PDMA | round 1 | round 2 |
|---|---|---|
| no LMCache (recompute) | 7.95 s | 7.97 s |
| LMCache, DRAM L1 | 8.12 s | **0.63 s** |
| LMCache, GDS L1 as shipped (5 runs incl. nvidia-fs, `--max-workers` 1 and 4) | 9.5–10.7 s | **13.4–14.5 s** |
| LMCache, GDS L1 with stream flags `0xF` (2 runs) | 8.4–8.6 s | **4.96–5.03 s** |

As shipped, the GDS tier makes repeated prompts 1.7x slower than recomputing them. LMCache's log shows why at
the surface: round 1's 126,976 tokens take 20–22 s to store, so when round 2 starts most chunks are not yet in
the tier and only 25,088 tokens are retrieved; the rest are recomputed while the store backlog runs.

**GDSight (toolkit-libcufile tracer with the new `cuFileWriteAsync` probe; `tools/async_ops.py`,
`lmcache/lmc_gds_run1.*`).** All 496 store writes are `cuFileWriteAsync` calls of 14 MiB, all 4 KiB aligned,
issued from one thread. The enqueue call itself takes 17 ms at p50 and 80 ms at p90, 21.2 s of the 22.2 s
store span; 6,382 of the 6,924 NVMe write commands in that span are issued inside an enqueue call (about
13 MiB of each 14 MiB chunk). The "async" write completes before it returns, so one thread writes the KV
strictly one chunk at a time. Round 2's reads are 170 `cuFileReadAsync` (1,372 MiB, matching 1,372 NVMe
commands of 1 MiB and the nvidia-fs counter on the nvidia-fs run). The LMCache code submits with no sync
("Stream-ordered, no sync", `gds_context.py`).

**Cause, isolated** (`workloads/survey/stream_async_bench.py`: 64 x 14 MiB on one registered stream, the
same bindings LMCache uses):

| cuFile stream API | write: in calls / total | read: in calls / total |
|---|---|---|
| `cuFileStreamRegister` flags `0x7` (LMCache's) | 1.06 / 1.09 s | 0.60 / 0.62 s (1.42 GiB/s) |
| stream not registered | 1.08 / 1.12 s | 0.61 / 0.64 s |
| flags `0xF` (adds "all inputs 4K aligned") | **0.12** / 0.94 s | **0.21** / 0.36 s (2.42 GiB/s) |

Same on nvidia-fs (`0x7`: 1.04 / 1.07 s, `0xF`: 0.12 / 0.91 s) and with cuFile 1.14 (version 1140: `0x7`
1.05 / 1.08 s, `0xF` 0.12 / 0.93 s). Unless the stream is registered with all four flags, the call performs
the I/O before returning; with `0xF` it returns in ~2 ms and reads also run 1.7x faster.

**Checks.**
- True: ✓ six as-shipped LMCache runs on both transports, two patched runs, the microbenchmark on two
  transports and two cuFile versions; the one-line change is the only difference (`lmcache/lmcache_stream_flags.patch`).
- Novel: partly. **The symptom is published; the cause and the fix are not.** uGDS (Wei et al., arXiv
  2610.30868, Oct 22, 2026) reports that "inside LMCache, time blocked in GDS submission calls accounts for
  99.6% of wall-clock time" and that on a single stream "GDS retains only 40.8% of its synchronous 16-MiB read
  bandwidth", and attributes it to GDS's design ("heavy synchronous submission blocking and inefficient
  single-stream asynchronous dispatch"), answered with a new user-space library. Their GDS stream baseline
  registers streams with flags 0 (`cuFileStreamRegister(s, 0)`, `test/perf/cufile_bench.cu` in
  ScaleX-IO/uGDS) and their LMCache baseline uses LMCache's `0x7`: both are the configurations measured here
  to block. Neither they nor NVIDIA's docs say that the blocking depends on the flags: the cuFile spec says
  `cuFileReadAsync`/`cuFileWriteAsync` "will not block the host thread for IO completion" (§3.4.3, §3.4.4)
  and only that `0xF` "will perform best" (§3.4.1). No LMCache issue mentions it; `0x7` is in its cuFile,
  hipFile and muFile backends. Not found either: LMCache #6889 (failed transfers ignored), the LMCache
  Phoenix blog (Nov 9, 2026), Range (arXiv 2610.21241), NVIDIA's performance-troubleshooting guide.
- Not obvious: ✓ the API is documented as asynchronous, the library's code is written as asynchronous, and
  the inputs are already page aligned; the only symptom is slow stores and cache misses.
- Needs GDSight: ✓ the server log shows slow stores; runtime-check would pass the run (direct reads and writes);
  what shows the cause is the per-op trace of the async ops, with device commands placed inside the enqueue
  window. This needed a new probe (`cuFileWriteAsync`).
  *Revised by H1 (E32): Nsight Systems shows the waiting call and the I/O on cuFile's threads too (cuFile NVTX ranges,
  syscall trace); the check holds against the server log and runtime-check, not against Nsight.*

**Fix.** In LMCache: register streams with `0xF` when inputs are 4 KiB aligned (they are). In cuFile:
make `0x7` (or unregistered) submissions asynchronous as documented, or document that they block.

**On the current stack (2026-11-29, `EXPERIMENTS.md` E19–E22).** Driver 615.71.09 changes nothing: with cuFile
1.13, LMCache as shipped again takes 13.4–14.2 s in round 2 against 5.0 s with `0xF`. cuFile 1.15, 1.17 and 1.19 behave
like 1.13. cuFile **1.20** (GDS 1.20, CUDA 13.5, released Nov 17, 2026) changes it, and its release notes don't say so:
- with `0x7`, reads now return early, as with `0xF`;
- writes with `0x7` still run inside the call for about half of their time;
- LMCache as shipped takes 5.5 s in round 2 (`0xF`: 5.0 s).

GDSight on driver 615 traced cuFile 1.20 without a rebuild and shows the remaining part directly: with `0x7`, 430 of
432 NVMe write commands are issued while `cuFileWriteAsync` is still running.

What this means for the finding:
- every deployment on cuFile ≤ 1.19 (all CUDA 12.x and 13.0–13.4 installs, and the PyTorch cu12 wheel's 1.14) still
  has the full cost;
- on 1.20 the write side remains;
- `0xF` is still the fix in LMCache.

Novelty now: the blocking and the flag dependence are undocumented in every version, and the 1.20 change is
undocumented too.

**Traced in the real workload on 1.20** (E31, kernel 7.0):
- One cuFile I/O thread issues all of the server's device I/O; the "async" call only waits for it, and the calling
  thread issues none.
- With 1.20, store calls take ~17 ms with either flag, the drive's time for 14 MiB, so on one NVMe drive stores are
  drive-bound either way. 1.20 removes 1.13's 70 ms p90 store tail.
- The remaining 10% round-2 gap between `0x7` and `0xF` comes with 8% less KV retrieved (5.0 against 5.5 GB). Why
  is not yet determined.

GDSight's part: the thread attribution, the per-call wait distribution and the retrieval volume per run. The client
sees only round times, and runtime-check passes all three runs.

**Repetitions and a larger model** (untraced, `workloads/survey/lmc_runs.sh`, `lmcache/f4_7b.jsonl`,
`lmcache/f4_14b.jsonl`; flags switched in the installed LMCache file and restored to `0x7` after):

| round 2 (round 1 in brackets) | 7B, 16 x 8,000 tokens, 3 runs | 14B, 8 x 8,000 tokens, 2 runs |
|---|---|---|
| no LMCache (recompute) | 7.96–7.97 s (8.03–8.07) | 8.05 s (8.13–8.15) |
| LMCache, DRAM L1 | 0.63 s (8.12–8.15) | 1.60–1.61 s (8.25–8.26) |
| LMCache, GDS L1, `0x7` (as shipped) | 14.18–14.30 s (10.54–10.61) | 17.02–17.46 s (13.21–14.26) |
| LMCache, GDS L1, `0xF` | 4.76–5.01 s (8.42–8.65) | 11.51–12.19 s (8.45–8.52) |

On 7B the result is as before. On 14B the KV is 3.4x larger per token (196 KB), 12.4 GB for the 8 prompts: `0xF`
removes the round-1 slowdown (8.5 s against 13.2–14.3 s) and reads twice as fast where it reads (the same 25,088
retrieved tokens in 3.3 s against 7.2 s), but at this drive's ~1 GB/s write rate the stores are not finished when
round 2 starts, so both GDS variants retrieve only 25,088 of 63,488 tokens (DRAM: 55,552) and round 2 stays slower
than recomputing. The flag fix is necessary, not sufficient: with KV this large a single NVMe drive is the limit.

**Not tested.** GDS 1.17+, other storage (faster or several drives), more than one GPU.

---

**Refined by E38 (nanalyzer over Nsight and GDSight traces of the same runs).**
1. **0xF on cuFile 1.13 in the microbenchmark (E36 W3, E37 W3):** the "returns in ~2 ms" holds for the writes only.
   - **Writes:** median `cuFileWriteAsync` call 8 µs; 12.7% of device write time falls inside write calls.
   - **Reads:** still finish inside the call. All DMA linked to a call happens before it returns (45 of 64 calls
     with links), and 99.3% of device read time falls inside read calls (Nsight block requests).
   - **Where the speedup comes from:** the reads are about 2x faster per call (median 5.2 ms vs 10.0 ms). That is
     consistent with the Nsight analyst's E36 observation that 0x7 splits each 14 MiB request into staged 1 MiB
     pieces and 0xF does not.
   - The table above already hints at this: 0xF reads spend 0.21 s of 0.36 s inside the calls.
2. **0xF in LMCache's server** (E37 `lmc_0xF`, cuFile 1.13), the writes do not return early either. Both sources
   agree:
   - GDSight: 437 of 496 writes did all their linked work before returning;
   - Nsight: 88% of device write time falls inside the write calls;
   - the stream calls hold 67% of the server's I/O phase, against 85% with 0x7;
   - round 2 is still much faster (14.0 → 4.7 s).

   Why the server's writes block while the microbenchmark's return early is not determined. One untested
   possibility: the server waits on the stream between submissions.

## C5 (confirmation; target deprecated). Dynamo KVBM reads its disk tier back in per-layer 32 KiB pieces

**Setting.** Dynamo KVBM 1.6.1 (`kvbm[cu12]`, NIXL 1.3.2) with vLLM 0.32 (`DynamoConnector`, engine
in-process: with the engine in its own process the connector segfaults on this vLLM), the same two-round
workload as F4 (`workloads/survey/kvbm_sweep.sh`). KV block: 28 layers x 16 tokens x 2 KiB = 917,504 B.

| 16 x 8,000 tokens, P2PDMA, 3 runs | round 1 | round 2 |
|---|---|---|
| no offload | 8.04–8.09 s | 7.94–7.97 s |
| KVBM host tier 16 GB | 9.50–9.53 s | 0.71–0.73 s |
| KVBM host 4 GB + disk 32 GB, defaults | 9.53–9.54 s | 9.37–9.42 s (0% hits on both tiers) |
| same, `DYN_KVBM_DISABLE_DISK_OFFLOAD_FILTER=true` (4 runs) | 9.49–9.51 s | 2.38–3.52 s |

With the defaults the disk tier is never used in this workload: KVBM's frequency filter only writes a block to
disk once it has been reused, and the 4 GB host tier, cycled in the same order each round, evicts every block
before it is asked for again. That is KVBM's policy plus the workload, not I/O. The round-2 spread with the
filter off follows the host/disk/recompute hit mix in KVBM's own stats.

**GDSight (system tracer, `tools/trace_summary.py`, `kvbm/kvbm_nf_summary.json`).** Offload host to disk:
5,860 POSIX `pwrite`s of exactly one block (917,504 B), ~540 MiB/s. Onboarding disk to GPU in round 2:
124,656 reads of 32 KiB, each with a `pci_p2pdma_map_segment` (direct over P2PDMA), p50 1.7 ms on ~127
threads, ~2 GiB/s at the drive, 3.9 GB in ~2 s. The disk copy of a block is contiguous, but it is read back
as 28 pieces because vLLM's device cache is layer-separate. `gdsio` at 128 threads: 32 KiB reads give
1.97 GiB/s on P2PDMA, nvidia-fs and into host memory alike; 896 KiB give 2.94 GiB/s. So the cost (~0.6 s of
round 2) is the drive's small-I/O ceiling, not GDS.

**Checks.** True ✓. Novel ✗: ai-dynamo/dynamo #12750 reports the same fragmentation on NFS (16.1 kB/op on
read vs 768 kB/op on write); its fix (PR #13184, `DYN_KVBM_DEVICE_LAYOUT_TYPE=fully_contiguous`) was closed
unmerged on 2026-09-10 "because KVBM is no longer supported". KVBM is deprecated since Dynamo 1.5.0 and was
removed from `main` on 2026-11-20 (PR #18651); its successor (the KV Cache Controller, DEP #11673) is not
public yet. Value here: GDSight shows the same problem on local NVMe through GDS without NFS mountstats, and
bounds it (the drive's 32 KiB ceiling).

---

## C6 (confirmation with mechanism). cuFile's batch API pays ~0.45 ms per batch slot, serially, the first time each slot is used in a process

**Setting.** `workloads/survey/batch_bench.py` (ctypes, no PyTorch, toolkit libcufile 1.13.1): batches of N
entries of 128 KiB into a registered 16 MiB GPU buffer; submit, then poll `cuFileBatchIOGetStatus`. All
variants, reads and writes: `workloads/survey/batch_runs.sh` -> `batch/batch_runs.jsonl`.

uGDS (arXiv 2610.30868) reports a first-batch penalty of 90.84 ms (read) / 117.65 ms (write) at batch 128
and gives the cause as a guess: "we suspect cuFile also lazily allocates per-request batch state".

| P2PDMA, read | first batch | later batches |
|---|---|---|
| batch 16, 32, 64, 128 in one process (16, 16, 32, 64 slot indices new) | 8.3 / 8.1 / 15.2 / 29.4 ms | 0.9 / 1.6 / 3.0 / 6.0 ms |
| batch 128, fresh process (3 runs) | 61.8–68.7 ms | 6.0–6.1 ms |
| batch 128 again in the same process, new handle | 6.1 ms | 6.0 ms |
| new batch handle for every batch | 63.4 ms, then 6.0 ms | — |
| 64 entries cycling through 256–1,024 distinct buffer addresses | 31–34 ms | 3.0–3.1 ms |

The cost is per slot index (0..`io_batchsize`-1), process-wide, once: not per handle, not per buffer address,
not per byte (4 KiB to 1 MiB entries all ~0.55 ms per new slot). It is the same on nvidia-fs, with an
unregistered buffer, and for writes (33 ms first vs 8 ms later at batch 64). Steady writes run ~990 MiB/s at
every batch size, so uGDS's write collapse does not reproduce here.

**Mechanism.** GDSight (`tools/batch_timeline.py`): in the first batch the 128 NVMe commands reach the drive
one at a time over 61.5 ms, 446 µs apart; in later batches all 128 go out within 2.4 ms, 13 µs apart. The
submit call returns in 0.27 ms; the setup runs on cuFile's four batch worker threads before each entry's I/O.
`strace` (batch 128 minus batch 16, 112 new slots): per slot, one 1 MiB `mmap` of `/dev/nvidia-fs0` and one
nvidia-fs `ioctl`, one 1 MiB `mmap` of `/dev/nvidia-uvm` and ~7 uvm `ioctl`s, two anonymous 1 MiB mappings,
~5 `clock_nanosleep`. 1 MiB is `per_buffer_cache_size_kb`, which is also the limit cuFile applies in a batch
to `devPtr_offset + size` (larger values fail with `CU_FILE_INTERNAL_ERROR` 5030, logged as "IO limits not
supported"; plain `cuFileRead` has no such limit for a registered buffer). The data does not go through those
buffers: 618 of 640 entries are direct P2PDMA reads into the registered buffer (`op_table.py`).

**Checks.** True ✓ (five variants, two transports; strace and GDSight agree). Novel: partly. uGDS guessed lazy
per-request state; the per-slot, once-per-process, serial-on-worker-threads shape, its size (~0.45 ms per
slot) and the workaround (one warm-up batch of `io_batchsize` entries at start-up) are new as far as found.
Not obvious ✓. Needs GDSight: the serial command issue inside the first batch ✓; strace gives the per-slot
system calls. Impact: one-time, ~60 ms per process at batch 128, small for a long-running server.

**Tool fixes this needed.** cuFile's batch I/O runs on its worker threads, where the tracer sets no `corr_id`
(614 of 640 P2P mappings had none), and all entries of one submit share its `corr_id`. `op_table.py` now
groups ops by `corr_id` and links a mapping without one to the NVMe command it follows (~5 µs later) on the
same thread; before, 614 of 640 direct batch entries were reported as host-staged. Re-run on `kvikio_reg`:
same result as recorded.

**On the current stack** (`EXPERIMENTS.md` E21, one run each): the first-use penalty shrinks from cuFile 1.17
(batch of 128 read: first 10.9 ms against 7.2 ms steady) and is gone in 1.20 (7.6 / 7.3 ms). In 1.15.1 it is larger
(69.7 ms). Steady-state batch-128 reads look ~20% slower from 1.17 on (7.2–7.3 against 6.0 ms; not confirmed).

---

## O4 (observation). In a PyTorch process, NIXL's GDS plugins run on PyTorch's wheel libcufile, not the toolkit copy they link

NIXL's `libplugin_GDS_MT.so` (nixl-cu12 1.3.2) has `DT_NEEDED libcufile.so.0`, which `ldd` resolves to the
CUDA toolkit copy (1.13.1). In vLLM's venv, `import torch` already maps the `nvidia-cufile` wheel's
`libcufile.so.0` (1.14.1.1), and the plugin's dependency resolves to that loaded soname (`/proc/self/maps`
after `create_backend("GDS_MT")`). So KVBM's GDS I/O ran on cuFile 1.14 although `ldd` and every install-time
check point at 1.13, and a tracer or `gds_stats` aimed at the toolkit library sees no cuFile calls. Which
cuFile a GDS application runs is decided by import order. Not a performance finding; it matters for diagnosis
(gds-diag inspects the toolkit installation), and it is why the C5 trace has kernel events only.

---

## C7 (comparison). On one local NVMe, GDS moves KV no faster than vLLM's CPU-staged filesystem tier; what differs is how much DRAM each needs

**Setting.** The two-round workload of F4 and C5 with vLLM 0.32's own offloading (`OffloadingConnector`,
`TieringOffloadingSpec`: a CPU primary tier, and a filesystem secondary tier on the same NVMe that writes one
file per 16-token block with POSIX `O_DIRECT`, 16 read and 16 write threads; `workloads/survey/native_sweep.sh`).
Against LMCache's GDS L1 tier with the F4 fix (no DRAM tier; reads go straight to GPU memory).

| 16 x 8,000 tokens, P2PDMA, 3 runs | round 1 | round 2 |
|---|---|---|
| no offload | 8.04–8.09 s | 7.94–7.97 s |
| vLLM native, CPU tier 16 GB | 8.06–8.11 s | 0.73–0.74 s |
| vLLM native, CPU 4 GB + filesystem tier (4 runs) | 8.15–8.24 s | 2.23–3.26 s |
| vLLM native, CPU 1 GB + filesystem tier | 8.10–8.25 s | 7.12–7.45 s |
| LMCache GDS L1, flags `0xF` (F4, 2 runs) | 8.4–8.6 s | 4.96–5.03 s |

**GDSight (system tracer, `tools/trace_summary.py`, `native/native_cpu{4,1}_summary.json`).** With 4 GB: all
8,000 blocks are written as one 917,504 B `write` each at ~0.9 GiB/s (the drive's write rate) on background
threads, some still running when round 2 starts; round 2 reads 3,519 blocks (3.2 GB) from disk at 1.9–2.3 GiB/s
into host memory, the rest coming from the CPU tier. LMCache's GDS reads in F4 run at ~2.0 GiB/s straight into
GPU memory. Per byte off the drive the two paths are the same: both at this drive's limit. With 1 GB: only
6,204 of 8,000 blocks ever reach the disk (blocks leave the CPU tier before they are written), and round 2 reads
1,660 blocks in bursts between recomputation.

**Reading.** On a single local NVMe drive GDS gives no bandwidth advantage over a well-built `O_DIRECT` path
through DRAM; the end-to-end gap to LMCache's GDS tier comes from the DRAM hits and from stores that overlap
compute. What the CPU-staged path needs is a DRAM tier sized to the work in flight: at 1 GB it loses a fifth of
its stores and nearly all reuse, while LMCache's GDS tier uses no DRAM at all. GDS's case on this hardware is
DRAM capacity and host memory bandwidth, not speed; the bandwidth case would need more drives than one GPU's
PCIe link can absorb through DRAM, which this node cannot test.

**Checks.** True ✓ (3–4 runs per arm, two traces). Novel: no (the trade-off is GDS's documented rationale).
Useful as a measured comparison point for the pitch. Not tested: the run-to-run split of the 4 GB arm (2.2 vs
3.1–3.7 s; the traced 3.69 s run still had round-1 writes in flight during round 2, which suggests store timing).

---

## C8 (observations). SGLang HiCache with NIXL's GDS plugins: no GPU-direct transfer, page-cache reads, and an unexplained stall

**Setting.** SGLang 0.5.10.post1 (the newest release built for CUDA 12; 0.5.11+ need CUDA 13), NIXL cu12, HiCache
with a 4 GB host tier (L2), `page_first` layout, write-through, and the NIXL L3 storage tier on the NVMe
(`SGLANG_HICACHE_NIXL_BACKEND_PLUGIN` = POSIX, GDS_MT or GDS; `workloads/survey/sgl_kv.py`). GPU memory is capped
(`mem_fraction_static` 0.45) so that L1 + L2 cannot hold the 6.9 GB of KV. All runs: `sglang/sgl_runs.jsonl`.

| 16 x 8,000 tokens, P2PDMA | round 1 | round 2 |
|---|---|---|
| plain SGLang (radix cache in GPU only) | 8.56 s | 8.43 s |
| HiCache, L1 + L2 only | 13.98 s | 11.49 s |
| HiCache + NIXL L3, any plugin (POSIX, GDS_MT, GDS; 8 runs) | 13.67–13.96 s | 10.77–10.85 s |
| same, round 2 sent one prompt at a time (all 126,976 tokens from L3) | 13.0–13.96 s | 2.2–35.9 s |

(One 58.8 s round 1 was the first run in a fresh venv, which includes one-time kernel compilation; it did not
repeat in three POSIX reruns.)

**What GDSight shows** (wheel-libcufile tracer pointed at SGLang's copy, per O4; `tools/trace_summary.py`,
`tools/read_gaps.py`, `tools/hicache_pause.py`):
- **No GPU-direct transfer with the GDS plugins.** HiCache registers only its host pool (`"DRAM"`), and every
  `cuFileWrite`/`cuFileRead` (1.75 MiB, half a 64-token page) contains one `pwrite`/`pread` of the same size from or
  into host memory. SGLang's NIXL README describes GDS as "direct data movement between storage and GPU memory,
  bypassing CPU memory copies"; in HiCache it is POSIX I/O on host buffers with extra per-transfer registration
  (one `cuFileHandleRegister` and one `cuFileBufRegister` per file, ~7,800 each, ~0.3 s in all). The per-file
  `cuFileBufRegister` calls fail: the page buffer lies inside the host pool HiCache already registered, so cuFile
  returns 5023 (`CU_FILE_MEMORY_ALREADY_REGISTERED`, 7,595 "already registered" lines in `cufile.log` for one run)
  and GDS_MT logs "buffer registration failed - will use compat mode" for each and carries on.
- **Round-2 "storage" reads come from the page cache.** The plugins open the page files without `O_DIRECT`: all
  4,000 round-2 reads (6.84 GiB) finish within a 2.0 s span with no NVMe read commands; the kernel writes the
  dirty pages back in a 3.4 GB burst. On a host with enough DRAM, a local-disk L3 measured this way is a DRAM
  measurement. With the cache dropped between rounds, round 2 took 8.1–15.5 s for both GDS_MT and POSIX.
- **With all 16 prompts queued, only one is reused** (SGLang's own `#cached-token` agrees: 7,936 of 126,976): L3
  data is staged through the 4 GB L2, which cannot hold the queue's prefetches. A policy limit, as in C7 at 1 GB.
- **An intermittent stall before round 2's first L3 read.** Each prompt's write-through goes out as one burst of
  250 writes (~48 ms) every ~0.74 s while round 1 runs; in the slow runs the last prompt's burst comes 4.3–9.2 s
  late, and round 2's reads start only with it (three traced runs: round 2 = 3.7 s + the pause). During the pause no
  cuFile call is in flight and the drive only writes back earlier pages. py-spy during a stall showed the scheduler
  polling `HiRadixCache.loading_check` and the prefetch thread opening page files one by one, but the stall
  stopped reproducing (0 of 7 runs after 04:22 UTC, cold or warm cache, round 2 = 2.2–2.9 s) before a GIL profile
  of a slow run was taken. Cause open; not storage.

**Checks.** The first two points: true ✓ (traces, NVMe commands, code); needs GDSight for the per-op view ✓
(the second could also be seen with `iostat`). Novel: mostly ✗ or outdated. SGLang's NIXL roadmap (#26693) lists a
backend refactor with `O_DIRECT` as done, and #45563 (Oct 2026) says the POSIX plugin now defaults to `O_DIRECT`,
so the page-cache point applies to 0.5.10, the newest release this CUDA 12 node can run; RFC #32841 documents that
the backend polls each transfer to completion with one transfer in flight per direction. The host-memory-only GDS
path and the README wording were not found in issues. The plugin comparison: no difference beyond run-to-run noise.
The stall: not established. Value for the pitch: low.

---

## C9 (confirmation). Makani's GDS rollout output (HDF5 `gds` VFD) works on P2PDMA and runs at the drive's write rate

**Setting.** NVIDIA Makani (commit d611b5ff4b, Nov 27 2026; `~/makani-venv`: PyTorch 2.13 cu129, h5py 3.14 built
against HDF5 1.14.5, torch-harmonics main) with hpc-io `vfd-gds` 1.0.3 as the `gds` driver (registered with h5py
via `H5Pset_driver_by_name`; Makani's own GDS image is internal). `workloads/survey/makani_rollout.py` drives
Makani's `RolloutBuffer` in streaming mode as its inferencer does: one `update()` per lead time writes a
(1, 1, 73, 721, 1440) float32 GPU tensor (303 MB) into the contiguous `fields` dataset; `enable_gds=True` hands
`write_direct` a numpy view of the GPU pointer. 2 forecasts x 6 lead times, every slab verified.

| 12 x 303 MB writes, P2PDMA, 3 runs | GB/s | slabs wrong |
|---|---|---|
| Makani default (host copy, page cache) | 0.773–0.785 | 0 |
| `enable_gds` (wheel cuFile 1.14.1.1) | 0.918–0.935 | 0 |
| `enable_gds` + HDF5 alignment 4096 | 0.911–0.916 | 0 |
| `enable_gds` + tensor registered with cuFile once | 0.919–0.923 | 0 |
| `enable_gds` on the toolkit cuFile 1.13.1 (`LD_PRELOAD`) | 0.921–0.929 | 0 |

**GDSight (wheel tracer on makani-venv's libcufile, `makani/makani_gds_trace.pfw.gz`).** Each update is one
`cuFileWrite` of 303,166,080 B at an unaligned file offset (the dataset starts at 17,168). cuFile splits it into
1 MiB `O_DIRECT` `pwrite64`s from its GPU bounce buffers on 5 threads, each with a P2PDMA mapping, plus a few
~290 KB writes and 4 KiB device writes for the unaligned head and tail; no device reads during any write (no
read-modify-write). The buffer is not registered, so every byte is staged through cuFile's 1 MiB bounce buffers.

**Reading.** On this drive the GDS path is correct and drive-bound (~1 GB/s writes, cf. C6), 18% above the default
path, whose number also leaves the data in the page cache. Alignment and registration change nothing measurable
here; they would matter on storage fast enough that the bounce copies or the unaligned edges become the limit.
Makani's HDF5 *data* backend has no GDS mode (O_DIRECT and ROS3 only), so GDS meets HDF5 in Makani only on this
output path. In a PyTorch process the VFD runs on PyTorch's wheel libcufile, not the toolkit one it links (O4).

**Checks.** True ✓. Novel: nothing new to report; this is a positive confirmation of a recent NVIDIA feature on
the P2PDMA transport, which Makani's public tests do not exercise (no test mentions `gds`). (An earlier version
of this card listed 7,595 "cuFileBufRegister … already registered" errors as an unexplained event of the first
Makani GDS run. They were not Makani's: cuFile appends to `cufile.log` in the working directory, and all 7,595 lines
carry 04:31:03 UTC and the PID of the SGLang GDS_MT run of C8, 26 minutes before the Makani venv existed. See C8 and
`EXPERIMENTS.md` E2.)

---

## F5 (candidate, strong; fixes prototyped). Reading a 2-D chunked HDF5 dataset into GPU memory through the GDS VFD moves it one chunk row at a time: 15x slower than reading to host memory, 9x worse again with the chunk cache off; a strided copy request makes it 29x faster

**Stack.** The finding is in HDF5 plus the GDS VFD and holds on the current, maintained versions: HDF5 2.3.0
(released 2026-11-25) with hpc-io `vfd-gds` 1.0.3 (released 2026-04-03), and on HDF5 1.14.5. It was first seen in
NVIDIA Legate, which reached end of life (final release v26.06.01, 2026-07-20; the `nv-legate` organization,
including its `vfd-gds` fork, is archived; cuPyNumeric's README points to nvmath-python, CuPy with mpi4py or Dask,
JAX and PyTorch as alternatives, none of which reads HDF5 into GPU memory). Legate stays below as the case that
exposed it, not as the target.

| C reader (`workloads/survey/h5_gpu_read.c`), 256 MiB 8192 x 8192, P2PDMA | HDF5 1.14.5 | HDF5 2.3.0 | `cudaMemcpy` (2.3.0) |
|---|---|---|---|
| default driver, host memory | 0.25 s | 0.26 s | 0 |
| GDS VFD, 256 x 256 chunks, default chunk cache (1 MiB in 1.14, 8 MiB in 2.3) | 3.68 s | 3.77 s | 262,147 |
| same, chunk cache 0 | 32.46 s | 32.64 s | 3 |
| GDS VFD, 64 x 8192 chunks (full width) | 0.16 s | 0.13 s | 131 |

**How it was found: Legate 26.01** (end of life) (`legate==26.1.0`, the newest CUDA 12 build; `~/legate-venv`), whose HDF5 reader
(`legate.io.hdf5.from_file`) reads through its bundled `vfd-gds` (the nv-legate fork, now archived) and bundled
cuFile 1.14.1. Its runtime option `--io-use-vfd-gds` defaults to `true` (`LEGATE_CONFIG=--help`; the `legate`
launcher's help says "default: False"), and the manual says Legate enables GDS automatically when it is available.
The read task opens the file with `H5Pset_fapl_gds(4096, 4096, 16 MiB)` and issues one `H5Dread` of its slice
into the GPU destination with default dataset access and transfer properties (`read.cc`). With GDS off, a GPU
task reads into a zero-copy host buffer and does one copy to the GPU. Workload (`workloads/survey/legate_h5.py`):
the same 4 GiB float32 array (32768 x 32768) as one contiguous and three chunked files, read on one GPU, values
checked every run.

| Legate 26.01, 1 GPU, 4 GiB, P2PDMA | GDS on (default) | GDS off |
|---|---|---|
| contiguous | 2.07–2.15 s | 2.24–2.26 s |
| 256 x 256 chunks (256 KiB) | **159.7–161.8 s** | 2.71–2.72 s |
| 1024 x 1024 chunks (4 MiB) | **162.9–163.3 s** | 3.04–3.08 s |
| 16 x 32768 chunks (2 MiB, full width) | 3.64–3.66 s | 2.20–2.30 s |

h5py on the same files (HDF5 2.0, host memory): 1.9–2.4 s for all three.

**What GDSight shows, and the mechanism.** A traced Legate read of a 256 MiB, 256 x 256-chunked file
(`legate/legate_small_trace.pfw.gz`): the file I/O is 1,024 `pread`s of 256 KiB (121 ms of a 10.8 s read), and
the rest of the time comes with 261,070 eight-byte `write` calls, ~255 per chunk, one per chunk row. Counting
`cudaMemcpy` in the CUDA runtime (`workloads/survey/cudamemcpy_count.bt`): **262,144 calls of exactly 1 KiB**
(9.0 s inside them) with GDS on, 0 with GDS off (0.45 s). HDF5 reads each chunk into its chunk cache in host
memory and scatters it into the strided GPU destination row by row, each row through the VFD's memory-copy
callback, a synchronous `cudaMemcpy` (~35 µs each in Legate). Code path (HDF5 2.3.0): a cached chunk is read as
compact storage (`H5Dchunk.c`, `cpt_store.compact.buf = chunk`); because the GDS VFD sets `H5FD_FEAT_MEMMANAGE`,
`H5D__compact_readvv` copies with `H5VM_opvv` and `H5D__compact_iovv_memmanage_cb`, one
`H5FD_ctl(H5FD_CTL_MEM_COPY)` per contiguous sequence; the caller of every one of the 262,144 `cudaMemcpy` calls is
`H5FD__gds_ctl` (bpftrace `ustack`, address resolved against the VFD library). The copies are classified
device-to-device: the VFD's `is_device_pointer()` tests `cudaPointerAttributes.devicePointer != NULL`, and under
HMM (`nvidia-smi`: Addressing Mode HMM, `pageableMemoryAccess = 1`) every host pointer has a device pointer, so
every copy is labelled D2D. The label does not change the cost (1 KiB pageable→device: 14.1 µs as H2D, 13.9 µs as
D2D), but it makes host→host copies `cudaMemcpy` calls (2.4 µs vs 0.09 µs for `memcpy`), so reading the same file
into *host* memory through the GDS VFD is also slow: 18.8 s vs 3.9 s with the default driver for 4 GiB
(`EXPERIMENTS.md` E1, E3). The count is chunks x rows per chunk, i.e. the
dataset's row count times the number of chunk columns: 4.2 million for the 4 GiB files whatever the chunk size,
which is why 256 KiB and 4 MiB chunks are equally slow.

It is HDF5 plus the GDS VFD, not Legate's copy of them: the C reader above, one `H5Dread` of the whole dataset into
`cudaMalloc` memory, on HDF5 1.14.5 and 2.3.0 with hpc-io `vfd-gds` 1.0.3 (1.14.5 run with device-read counts):

| C reader, 256 MiB, P2PDMA | read | `cudaMemcpy` | device reads |
|---|---|---|---|
| default driver, host memory | 0.25 s | 0 | 256 MiB |
| GDS VFD, 256 x 256 chunks, default cache | 3.68 s | 262,147 (3.06 s) | 256 MiB |
| same, chunk cache 64 MiB | 3.79 s | 262,147 | 256 MiB |
| same, **chunk cache 0** | **32.46 s** | 3 | **1.28 GB** |
| GDS VFD, 64 x 8192 chunks (full width), cache default or 0 | 0.16 s | 3 | 256 MiB |

With the cache off, the scatter happens at the storage end instead: GDSight shows 262,144 `cuFileRead`s of 1 KiB,
each issued as an `O_DIRECT` `pread64` of 4 or 8 KiB into GPU memory, so the drive reads 5x the data. Full-width
chunks map each chunk to one contiguous range of the destination and avoid both.

**Checks.**
- True: ✓ two reps per Legate cell on the 4 GiB files, the 256 MiB file traced and probed, the effect reproduced
  outside Legate on the maintained VFD with HDF5 1.14.5 and 2.3.0, every read verified.
- Novel: the GDSight paper reports that the default chunk cache host-stages a *1-D* chunked dataset (one copy
  per chunk, +27% host CPU) and that disabling the cache "engages GDS but is slower". New here: for 2-D data the
  staging becomes one synchronous copy per chunk row (or one sub-4 KiB device read per row without the cache),
  which makes the GPU read 15–60x slower than reading to host; and Legate, an NVIDIA product, turns this path on
  by default. Prior report (found 2026-11-29): hpc-io/vfd-gds #11 (open since 2023), where a user's netCDF writes to
  chunked variables went through `H5FD__gds_ctl` copies instead of `cuFileWrite`; the maintainer answered that the
  chunk-cache path "is not well-adapted for the GDS VFD yet and so we currently incur the overhead from the copy
  back". So the host staging of chunked data is known qualitatively. Not in that issue or elsewhere: that the copy
  is one synchronous call per chunk row (so chunk shape, not size, decides), its size (15–60x for 2-D, worse for
  3-D, also for host destinations), the HMM pointer misclassification, and a measured fix. Legate's manual says
  larger chunks improve performance, while here chunk size makes no difference and chunk shape decides.
- Not obvious: ✓ the option is documented as one that "may dramatically speed up" I/O and is on by default; the
  reads complete correctly; the drive is idle 99% of the time.
- Needs GDSight: ✓ (since E13). GDSight showed that file I/O was ~1% of the read and that the cost tracked chunk
  rows, and it shows the per-row device reads with the cache off. The copies are in the CUDA runtime, first counted
  with a bpftrace uprobe; the tracer now probes `cudaMemcpy`/`cudaMemcpy2D`/`cudaMemcpyAsync` (opt-in,
  izzet/datacrumbs `feat/cudart-probes`), and one trace shows the whole mechanism: 1,024 `cuFileRead`s of 256 KiB
  into host chunk buffers followed by 262,144 `cudaMemcpy`s of 1 KiB (kind 3, 2.6 s of the read); with the patch,
  1,024 `cudaMemcpy2D`s of 256 KiB x 256 rows (0.12 s) (`legate/e13_h5_{h523,m2d}.pfw.gz`).
  *Revised by H1 (E32): Nsight Systems shows the whole mechanism as well (`cufile_posix_read` in every `cuFileRead`,
  262,144 one-KiB host-to-device copies in `cuda_gpu_mem_size_sum`), though its `cuda_memcpy_sync` rule does not flag
  them. runtime-check's WARN plus Nsight would find F5 without GDSight.*

**Fix, prototyped and measured** (`EXPERIMENTS.md` E3; local patches only, `workloads/survey/patches/`). HDF5
2.3.0: when the driver sets a new feature bit, `H5D__compact_readvv/_writevv` merge equal-length sequences with
constant strides into one strided copy request (`H5FD_CTL_MEM_COPY_2D`, an experimental `H5FD_ctl` opcode) instead
of one `H5FD_CTL_MEM_COPY` per sequence; ~100 lines, no change for other drivers. hpc-io `vfd-gds` 1.0.3: serves
it with one `cudaMemcpy2D`, and classifies pointers by memory type (host→host by `memcpy`). One `H5Dread` of the
4 GiB file, cold cache, median of 3, every element verified:

| 4 GiB, P2PDMA | stock → GPU | patched → GPU | stock → host (GDS VFD) | patched → host | default driver → host |
|---|---|---|---|---|---|
| 256 x 256 chunks | 61.06 s | **2.12 s** (29x) | 18.80 s | 3.94 s | 3.90 s |
| 1024 x 1024 chunks | 17.65 s | **1.94 s** (9x) | 8.17 s | 3.89 s | 3.89 s |
| full-width chunks / contiguous | 1.84 / 1.36 s | 1.83 / 1.36 s | 3.94 / 3.28 s | 3.61 / 3.25 s | 3.59 / 3.25 s |

The patched GPU read of 2-D chunks runs at 2.0–2.2 GB/s, ~1.9x faster than the default driver reading to host
memory, with no change for the layouts that were already fast. **Writes have the same defect and the same fix**
(`H5D__compact_writevv`; `EXPERIMENTS.md` E6): one `H5Dwrite` of a 256 MiB 256 x 256-chunked dataset from GPU
memory takes 4.40 s stock and 0.29 s patched (1024 x 1024: 1.12 → 0.19 s). **3-D chunks are worse and the same patch covers them** (E11): 1 GiB (64, 2048, 2048) with
(8, 128, 128) chunks, 30.3 s stock vs 1.20 s patched; (1, 256, 256) chunks 15.75 → 0.55 s (default driver into host
memory: 1.0 s). **The cache-off path has a VFD-only fix** (E16): HDF5 2.x hands a driver that implements
`read_selection` one (file, memory) selection pair per chunk; implemented in vfd-gds (one `cuFileRead` per chunk into
a registered device scratch buffer, then `cudaMemcpy2D` device-to-device), a 4 GiB 256 x 256-chunked read with the
cache off goes from 514 s to 5.2 s (1024 x 1024: 132 → 2.4 s) on stock HDF5 2.3.0, and to **1.54 s** with the
chunk reads run on 8 threads (E17; 1024 x 1024: 1.39 s; 3-D (8, 128, 128): 251 → 0.41 s), at the drive's rate, as fast
as a contiguous read and 2–2.8x faster than the default driver reading into host memory. The write-side mirror
(`write_selection`, E18) makes cache-off `H5Dwrite`s from GPU memory 11–27x faster (256 MiB, 256 x 256: 16.2 → 0.60 s),
though not faster than buffered host writes on this drive. The VFD pointer fix alone does nothing for GPU
destinations and most of the work for host destinations (18.8 → 5.0 s). Still open (default-cache path only): the remaining gap to contiguous (each chunk still
bounces through the host chunk cache). 3-D: with the patch each chunk plane is one request; a 3-D descriptor would
make it one per chunk. Users: chunk along the slowest dimension only (full-width
chunks), or read to host and copy once. Applications that wrap the VFD for GPU reads should default to the host
path for chunked layouts (Legate did the opposite; it is end of life).

**Not tested.** Legate 26.06 (CUDA 13 only), filtered datasets, more than one GPU or
rank, other chunk shapes, the remaining 1.6x of the full-width case (one serial `H5Dread` of unregistered chunks).
An `LD_PRELOAD` shim to disable the chunk cache inside Legate crashed against its renamed HDF5 and was not pursued.

---

## F6 (candidate, low impact). DeepSpeed's GDS handle never applies its own cuFile settings and replaces the user's; on a P2PDMA-only host with a user config, its "GDS" runs in compat mode

**Setting.** DeepSpeed 0.20.2 (released 2026-11-28; same code on master), DeepNVMe `gds_handle`, used by ZeRO-3
NVMe parameter swapping (`aio.use_gds`) and the FastPersist checkpoint writer. `deepspeed_py_gds_handle.cpp`
writes `local_cufile.json` (queue depth and thread counts derived from the handle's settings) into the working
directory and calls `putenv("CUFILE_ENV_PATH_JSON=$PWD/local_cufile.json")`.

**What happens** (`EXPERIMENTS.md` E4, E8; `workloads/survey/cufile_env_probe.c`, `ds_gds.py`):
- `putenv` does not expand `$PWD`; cuFile cannot open the literal path and silently uses `/etc/cufile.json`
  (nothing at log level ERROR). DeepSpeed's generated settings are never in effect (8 vs 12 threads with the
  absolute path).
- The same call replaces a `CUFILE_ENV_PATH_JSON` the user set. With a user config selecting nvidia-fs, the I/O
  went over P2PDMA; with the shipped `/etc/cufile.json` (P2PDMA off) and a user config enabling P2PDMA, it went
  over nvidia-fs (counters move; pinning 2 GiB took 0.01 s instead of 0.37 s).
- With nvidia-fs absent as well (simulated P2PDMA-only host, private mount namespace), cuFile logs
  `running in compatible mode` for DeepSpeed and `cuFile using (NVME P2PDMA)` for a plain process with the same
  environment: DeepSpeed's GDS handle does POSIX I/O through host bounce buffers. Data correct throughout.
- A two-line local fix (keep the user's variable, else use the absolute path) restores P2PDMA.

**Impact measured.** None on this node: 1 GiB tensor reads are drive-bound at 3.1 GB/s in every mode, and ZeRO-3
steady steps are 3.55 s in compat mode vs 3.70–3.98 s with the fix on P2PDMA (E8), because the step is ~80%
drive-bound and half of it is parameter write-back through libaio, which GDS does not carry (C10).

**Checks.** True ✓ (probe, DeepSpeed itself, cuFile log, nvidia-fs counters, 3 configurations). Novel ✓ (no
DeepSpeed issue or PR mentions `local_cufile.json` or `CUFILE_ENV_PATH_JSON`, searched 2026-11-29; the code's TODO
is about file location and multi-rank use). Not obvious ✓ (silent; the generated file exists in the working
directory and looks applied). Needs GDSight: ✗ for the cause (found by reading the code and confirmed with a
probe); runtime-check-style data-path checks (compat vs P2PDMA) are what would catch it in a deployment.
**Value for the pitch: low** (a DeepSpeed defect, no measured cost); worth a short note to DeepSpeed, drafted
only on request.

---

## C10 (confirmation). DeepSpeed ZeRO-3 NVMe offload: GDS carries only the parameter reads; the step is drive-bound and GDS gains ~5%

**Setting.** DeepSpeed 0.20.2, ZeRO-3, 1.07 B bf16 parameters offloaded to NVMe, optimizer on CPU, 1 MiB blocks,
QD 32, 8 threads (`workloads/survey/ds_zero_offload.py`, `EXPERIMENTS.md` E5, E7).

| P2PDMA, 3 runs x 5 steady steps | init | steady step (median, range) | peak GPU |
|---|---|---|---|
| aio (CPU bounce) | 17.7–17.9 s | 3.81 s (3.71–3.95) | 4.76 GiB |
| GDS (`aio.use_gds`) | 20.3–20.4 s | 3.61 s (3.55–3.75) | 5.59 GiB |

**What GDSight shows** (`deepspeed/e7_ds_zero_gds.pfw.gz`): one 2 GB `cuFileBufRegister` (0.36 s, F2's per-page
cost); swap-in as `cuFileRead`s of exactly one 128 MiB partition, each split into four 32 MiB P2PDMA `pread64`s;
no `cuFileWrite` after initialization although the drive writes ~2 GiB per step: the CPU optimizer leaves updated
parameters in host memory and DeepSpeed's handle sends host tensors to libaio. In the steady steps the device
moves 15.0 GiB in and 8.0 GiB out in 17.5 s, 14.1 s at the drive's rates.

**Reading.** On one drive ZeRO-3 NVMe offload is drive-bound and half of the I/O is write-back that GDS does not
carry, so GDS is worth ~5% per step and costs 2.5 s and 0.8 GiB of GPU memory up front. Checks: true ✓; novel: no
(DeepSpeed's own DeepNVMe material reports GDS gains for tensor I/O, not for this path; nothing new beyond the
numbers); needs GDSight ✓ for the split between cuFile and non-cuFile I/O. Value for the pitch: low, as coverage.

---

## C11 (confirmation). Zarr v3 into GPU memory: no F5-like scatter; scverse zarr-kvikio is the fastest path, KvikIO's GDSStore is often slower than reading to host

**Setting.** zarr 3.4.2, kvikio-cu12 26.10.0, zarr-kvikio 0.1.0, 1 GiB float32 arrays with 256² chunks (plain or
sharded 4096², uncompressed or zstd), whole-array reads, every element verified (`EXPERIMENTS.md` E9).

| 1 GiB, median of 3 | host | zarr GPU buffers | KvikIO GDSStore | zarr-kvikio |
|---|---|---|---|---|
| plain, uncompressed | 1.30 s | 2.14 s | 1.70 s | 1.02 s |
| sharded, uncompressed | 1.01 s | 1.35 s | 0.59 s | 0.54 s |
| plain, zstd | 2.03 s | 3.70 s | 3.28 s | 1.08 s |
| sharded, zstd | 1.69 s | 2.65 s | 2.43 s | 0.52 s |

**What GDSight shows.** Sharded reads by both KvikIO paths are 4 MiB `cuFileRead`s split into 1 MiB P2PDMA reads;
GDSStore issues them one at a time (0.66 s span), zarr-kvikio 8-wide (0.56 s). An apparent 1.9x zarr-kvikio
slowdown in the first runs was the one-time cuFile driver open inside its first GPU read (O5), which GDSight put on
a single 0.75 s `cuFileHandleRegister`.

**Checks.** True ✓. Novel: no defect; the numbers for zarr-kvikio 0.1.0 on P2PDMA are new but not a finding.
Needs GDSight ✓ for ruling out the false lead. Value: coverage, and a contrast for F5 (Zarr scatters on the GPU,
HDF5's GDS VFD on the host, one row per call).

---

## O5 (observation). Opening cuFile costs 0.65 s on P2PDMA vs 0.40 s on nvidia-fs, and lazy openers pay it on the first read

`cuFileDriverOpen` after CUDA init: 0.647–0.661 s (P2PDMA) vs 0.403–0.407 s (nvidia-fs), 3 runs each; the P2PDMA
open makes ~550 more `ioctl`s and ~75 more `mmap`s (bounce-buffer setup through the UVM P2P path, cf. F2).
zarr-kvikio opens cuFile on the first large GPU read and the HDF5 GDS VFD at file open/create, so short jobs and
first-request latency carry it (`EXPERIMENTS.md` E9, E10). Not tested with the batched UVM module.

**On the current stack** (E21): driver 615 with cuFile 1.13 gives the same times (P2PDMA 0.63–0.64 s, nvidia-fs
0.36–0.40 s). cuFile 1.20 opens faster on both transports (P2PDMA 0.28–0.32 s, nvidia-fs 0.04 s); P2PDMA still costs
~0.25 s more.

---

## C12 (confirmation; supports F2). InstantTensor's GDS backend avoids F2 by registering one fixed staging buffer; on P2PDMA it is the fastest vLLM loader here

vLLM 0.32 `--load-format instanttensor` (`instanttensor` 0.2.3, the loader ModelExpress prefers for local
safetensors), 7B checkpoint, cold cache, 3 runs (`EXPERIMENTS.md` E12):

| "Loading weights took" | P2PDMA | nvidia-fs |
|---|---|---|
| InstantTensor CUFILE | 5.89–5.94 s | 5.38–5.39 s |
| fastsafetensors | 7.91–7.92 s | 5.43–5.44 s |
| vLLM default / InstantTensor URING (its default) / AIO / MMAP | 7.46 / 7.40 / 7.22 / 6.66 s | |

**What GDSight shows.** InstantTensor registers one 1.02 GiB buffer once (0.20 s at F2's ~190 ms/GiB) and streams
8 MiB `cuFileRead`s through it on 32 threads; fastsafetensors registers each file's buffer, 14.2 GiB in four calls.
The transport penalty on P2PDMA is 0.5 s for the first and 2.5 s for the second.

**Checks.** True ✓ (3 runs per arm, two traces). Novel: the P2PDMA comparison and the backend ranking are new
(InstantTensor's source ranks CUFILE last, citing initialization overhead; here it is first by 1.3–1.5 s). Needs
GDSight ✓ for the registration and read pattern that explains it. Value for the pitch: medium, as evidence that
F2's cost is avoidable by design and that the right default depends on the transport.

---

## O6 (observation). DeepSpeed FastPersist's GDS mode on stock PyTorch moves a GPU checkpoint GPU → host → GPU before writing it, and is 16% slower than its aio mode

DeepSpeed 0.20.2 `FastFileWriter` (the FastPersist checkpoint writer; the engine's fast checkpoint engine calls
`torch.save(state_dict, writer)`), 4 GiB GPU state dict, 4 reps, all verified (`EXPERIMENTS.md` E15): `torch.save`
+ fsync 9.40–9.50 s, FastPersist aio 5.09–5.26 s, FastPersist GDS 5.92–5.98 s. Stock `torch.save` copies CUDA
storages to host and passes bytes to `writer.write`; the writer's direct `save_torch_storage_object_list` is never
called. GDSight with the new CUDA-runtime probes shows the extra 1 GiB of H2D copies per GiB saved in GDS mode,
refilling the GPU I/O buffer before the `cuFileWrite`s. Checks: true ✓ (4 reps, traces); novel: not found in
DeepSpeed's docs or issues (not searched exhaustively); needs GDSight ✓ (the copy round trip is invisible to
cuFile counters and to the writer's own statistics). Value for the pitch: low–medium (a GDS mode that pays to use
GDS); fix direction: hand GPU storages to the writer without the host round trip, or default to aio for GPU state.

---

## D1 (gds-diag, candidate). gds-diag's static checks misread a P2PDMA host on cuFile ≤ 1.15, and on cuFile 1.16+ `mount-check` fails a P2PDMA route that works at full rate

**Setting.** gds-diag 1.0.0 (NVIDIA MagnumIO, through izzet/nvidia-magnum-io `21328f6`) on driver 620.70.10, kernel
6.8.0-1068. It was run as a CUDA 12.8 user (cuFile 1.13) and as a CUDA 13.5 user (cuFile 1.20), both with P2PDMA
enabled in `cufile.json`. Every read on this host takes P2PDMA:
- runtime-check `--kernel-trace` counts 1,024 `pci_p2pdma_map_segment` and 0 nvidia-fs mappings per 1 GiB `gdsio` read;
- reads run at the drive's 2.9–3.0 GiB/s.

(`EXPERIMENTS.md` E24, raw `stack620/gdsdiag/`.)

**What gds-diag reports.**

| | cuFile 1.13 output | cuFile 1.20 output |
|---|---|---|
| `gdscheck -p` driver lines | `NVMe P2PDMA : Supported`, `NVMe : Supported` | `NVMe : p2pdma, nvfs, compat` |
| gds-diag's route reading | nvidia-fs active, P2PDMA **inactive** ("Direct GDS is still available via nvidia-fs/nvfs") | P2PDMA and nvidia-fs active |
| `mount-check` P2P DMA/C2C | WARN: ACS redirect "optional — alternate direct path active" | **FAIL: ACS redirect, route "blocked", exit 1** |

**Cause** (`checks/gds_report.py`).
- `_gdscheck_parse` reads only the `NVMe` line. In the ≤ 1.15 format, `Supported` there counts as "native active",
  and the separate `NVMe P2PDMA` line is never read.
- `_mark_alternate_path_exemptions` exempts the P2PDMA report's ACS FAIL only when the native route looks active.
- So with ≤ 1.15 output the ACS FAIL is hidden by a misreading, and with 1.16+ output it becomes a hard failure.

The ACS check itself treats ACS redirect as blocking P2PDMA, but here the kernel routes P2PDMA through the host bridge
(AMD EPYC 7763) at full rate.

**Checks.**
- True: ✓ on two views × one host, deterministic, with the cause read in the source. The runtime-check prototype gives
  the right verdict in both views (PASS for GPU-direct, WARN for CPU-only).
- Novel: not yet searched (gds-diag issues and docs).
- Not obvious: ✓. The same host flips from pass to fail with only the CUDA toolkit changed.
- Needs GDSight: no; found by running gds-diag across a stack change, as the user asked. It supports the pitch's
  point that static checks can't settle the data path and that run-time observation can.

**Fix (gds-diag).** Read the `NVMe P2PDMA` line, or `p2pdma` tokens, in both formats. Make ACS redirect a WARN for
P2PDMA when the kernel allows the host-bridge path, or confirm it at run time (runtime-check `--kernel-trace`).

---

## N1 (nvidia-fs, candidate). nvidia-fs's DKMS build takes the nvidia driver's symbol versions from the running kernel, so after a kernel upgrade it does not load

**Mechanism** (`EXPERIMENTS.md` E26a). nvidia-fs 2.31.5's `Makefile` calls `./create_nv.symvers.sh` without
`$(KVER)`, so the script defaults to `uname -r`. It then copies the `nvidia_p2p_*` CRCs from the nvidia DKMS
`Module.symvers` of the *running* kernel. DKMS builds nvidia-fs for a newly installed kernel before that kernel runs,
so the module is built with the old kernel's CRCs. After the reboot it is refused: "disagrees about version of
symbol nvidia_p2p_dma_map_pages", err -22. The CRCs really do differ per kernel build (0x485d6821 vs 0x214a496f).

**Seen twice on this node:** kernel 6.8.0-1051 → 6.8.0-1068, and 6.8.0-1068 → 7.0.0-1025, both with driver
620.70.10. Reproduced in both directions, and fixed by `@ ./create_nv.symvers.sh $(KVER)`
(`workloads/survey/patches/nvidia-fs-2.31.5-kver.diff`).

**Checks.**
- True: ✓ deterministic, cause read in the code, fix verified (correct CRC table chosen for a non-running kernel).
- Novel: ✓ so far. Same code on NVIDIA/gds-nvidia-fs master (v2.31.5); not in its issues (#45 is a different bug in
  the same script) or in the GDS release notes, whose "reinstall nvidia-fs-dkms after nvidia.ko" advice only works
  from the target kernel.
- Not obvious: ✓ the DKMS build reports success and `dkms status` says installed.
- Needs GDSight: no. Found while upgrading the stack, as the user asked. Whether gds-diag's `post-install`
  diagnoses this state (module built but refused at load) is to be checked with nvidia-fs unloaded.

**Impact.** P2PDMA hosts keep working. Hosts that need nvidia-fs lose direct GDS on the first boot after every kernel
upgrade, until someone rebuilds nvidia-fs from the new kernel.

---

## T1 (GDSight and runtime-check limitation, fixed in the forks). On kernel 7.0 GDSight's tracer would not start, and runtime-check's kernel trace called direct P2PDMA runs host-staged

Both broke on the same kernel change, and one also on a verifier change (`EXPERIMENTS.md` E27, E29). Kernels 6.17+ map
block I/O with the DMA iterator API and have no `pci_p2pdma_map_segment`, the function both tools used to see P2PDMA.
- **runtime-check** (izzet/nvidia-magnum-io) silently drops a missing function and counts zero direct reads: 4/4
  GPU-direct runs were called "Host-staged reads despite an active direct route". Fixed on branch
  `fix/runtime-check-p2pdma-kernel7` (`3568fac`): `__pci_p2pdma_update_state` on new kernels (1,024 per 1 GiB direct
  read, 0 host-staged), and "inconclusive" when no marker exists. 8/8 correct after.
- **GDSight's tracer** (izzet/datacrumbs) failed twice:
  - the p2pdma kprobe could not attach, which fails the whole skeleton;
  - 7.0's verifier rejected the cuFile batch probe (E2BIG).

  Fixed on branch `fix/kernel-6.17` (`3e4ed3f`): `bpf_loop` for the batch loops, plus a `__pci_p2pdma_update_state`
  variant of the p2pdma plugin. A traced read on 7.0 attributes all P2P mappings and NVMe commands.

**Why it matters for the pitch.** Kernel-internal markers age with the kernel. Both tools now detect a missing marker
instead of misreporting. A tracer for this stack needs a check per kernel line; GDSight now has one for 6.8 and 7.0.
Not yet done: choosing the variant at run time, and checking the `bpf_loop` change on 6.8 (bpf_loop exists since 5.17;
not run there yet).

## H1 (comparison). With Nsight Systems at full strength, GDSight's advantage on C3, F4 and F5 is integration, not visibility

`EXPERIMENTS.md` E32 ran C3, F5 and F4 on cuFile 1.20 under each of these tools, on the same cold-cache runs:
- iostat, `/proc/diskstats` and the nvidia-fs counters;
- cuFile statistics;
- strace;
- runtime-check;
- GDSight;
- Nsight Systems 2026.5.2 (the newest) in five configurations, up to every storage-related option. That means:
  - the `gds` and syscall traces;
  - GDS counters, storage metrics and GPU metrics;
  - OS-runtime file access;
  - ftrace on the NVMe and block tracepoints;
  - backtraces.

  The reports also went through Nsight's stats reports, expert rules and storage recipes.

**What Nsight showed.** cuFile 1.20 emits NVTX ranges whenever a profiler is attached, and KvikIO has its own.
- **C3:** the 2,000 KvikIO POSIX reads by name, and that each 1 MiB `cuFileRead` ends in a device-to-device copy from
  cuFile's GPU buffer.
- **F5:** that every `cuFileRead` took cuFile's POSIX path (`cufile_posix_read`), and the 262,144 one-KiB
  host-to-device copies.
- **F4:** that each `cuFileWriteAsync` waits about 15 ms while other threads do the I/O.

Joining Nsight's `block_rq_issue` records to those ranges by thread and time reproduces GDSight's per-class device
numbers: C3's 2,000 × 8 KiB, 15.62 MiB, 2.67×; F5's 256 MiB. Its `dma:dma_map_phys` ftrace records show GPU-direct
mappings inside the GPU BAR.

**What remains GDSight's and gds-diag's.**
- GDSight's analysis does the per-operation join itself and reports route, device commands and cost per operation
  in one step. In Nsight that join is custom code (about 70 lines here).
- GDSight's route evidence is the kernel's P2P mapping on by default. Nsight's default route evidence is cuFile's own
  labels, which read "NVFS" on P2PDMA; its kernel-level evidence needs a non-default tracepoint and the BAR address.
- runtime-check gives a run-level verdict with a mitigation in one command, without a profiler.
- Nsight sees what GDSight does not: driver-API copies, CUDA stream operations, backtraces, GPU metrics.
- Overheads on these runs were similar and small for both.

**Tool problems recorded on the way** (each reproduced in every case tried):
- `nsys --gds-metrics` makes the workload exit with SIGSEGV after it finishes. Its counters log "nvidia-fs driver is
  not loaded" on P2PDMA, though they still record throughput and latency.
- `nsys --ftrace` is refused while `tracing_on` is 1.
- `gds_stats` 1.20 reports 0 MiB for 224 MiB moved, crashes at every level, and loops writing blank lines once its
  target exits.

**Checks.**
- True: ✓, from each tool's own output.
- Novel and not obvious: not applicable (a comparison).

**What this changes:**
- the "Needs GDSight" checks of C3, F4 and F5 (annotated there);
- E31 result 1;
- the pitch's framing, which moves from "only GDSight + gds-diag can see this" to "they put it together".

The tool problems are candidates for the outward drafts (cuFile, Nsight); none was searched for prior reports yet.
Possible improvement, not tried: `dma:dma_map_phys` as a tracepoint marker for runtime-check and GDSight on
kernels that have it (T1).

**Follow-ups (E33).**
- cuFile's NVTX ranges carry no arguments (no size, offset or buffer); KvikIO's carry the request size.
- Nsight records kprobes and uprobes defined by hand in tracefs, with register arguments: 256 P2PDMA-mapping hits and
  256 `cuFileRead` records (buffer, size, offset) for a GPU-direct `gdsio` read, 0 for a CPU read. GDSight's eBPF
  probes differ from that only in what runs inside the probe (filters, entry/exit pairing, state, deep argument reads);
  E32's cases needed none of it.
- Nsight's CPU sampling took 7 samples on the registering thread during a 0.89 s P2PDMA registration and none in the
  per-page loop, so it does not show F2's cause; bpftrace did (E30). The reason it misses that kernel time was not
  determined.

**Attach and cold-analyst tests (E34, E35).**
- **Attach.** Started after a running KvikIO service, Nsight (system-wide) records none of its cuFile, KvikIO or CUDA
  calls; GDSight records all of them with P2P mappings and NVMe commands. For long-running services this is a measured
  difference.
- **Cold analysts.** Fresh agents given only the symptom solved F5 and C3 with either toolset (Nsight with NVIDIA's own AI
  skill pack, or GDSight + gds-diag), in 6–11 minutes each.
  - GDSight's answers carried per-op route and device evidence directly and exposed the VFD's wrong copy kind.
  - Nsight's carried CPU-sampling, backtrace and device-latency context.
  - So the earlier claim that Nsight "needs expert assembly" does not hold for these cases.
- **Neither toolset has I/O analysis built in.** Nsight's expert rules have nothing for I/O, and its one relevant rule
  excludes small host-to-device copies. GDSight's op_table is a per-op table, not a bottleneck detector.

**Screening test (E36).** Given no symptom, both arms screened five blinded workloads correctly and called the
control healthy.

| | Nsight + skill pack | GDSight + gds-diag |
|---|---|---|
| core items (of 19) | 18 | 19 |
| bonus items (of 5) | 0 | 3 |
| errors | 0 | 2 |
| time | ~18 min | ~26 min |

Each found true problems the other missed. Nsight's copy records showed that fastsafetensors' registered buffers are
barely used (F2), which GDSight's `op_table` mislabeled.
