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

## O1 (observation, not a GDSight finding). Registering a buffer costs ~13x more on P2PDMA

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

## F2 (candidate, strongest). On P2PDMA, fastsafetensors' default buffer registration cancels most of what GDS gains vLLM's weight loading

**What.** fastsafetensors 0.5.0 registers each shard's GPU buffer with cuFile by default
(`copy_files_to_device(use_buf_register=True)`). vLLM's `--load-format fastsafetensors` (single GPU, the
only case where it uses GDS) goes through `ParallelLoader`, which uses that default and exposes no way to
change it. On the P2PDMA transport each registration costs ~0.2 ms/MiB (O1), 628–685 ms per ~3.9 GB shard;
it sits on the load's critical path, and fastsafetensors' reads that overlap it slow down about tenfold.

**Real vLLM engine** (vLLM 0.32.0+cu129, PyTorch 2.13.0+cu129, fastsafetensors 0.5.0, wheel libcufile
1.14.1.1; `LLM(model=..., load_format=..., enforce_eager=True)`, Qwen2.5-7B config and tokenizer with the
synthetic 7B weights; vLLM's own "Loading weights took X seconds"; cold page cache; 3 reps;
`vllm/vllm_sweep.jsonl`). "Without registration" changes only the default of `use_buf_register` through
`workloads/survey/no_register/sitecustomize.py`; vLLM has no setting for it.

| vLLM "Loading weights took" | P2PDMA | nvidia-fs |
|---|---|---|
| `--load-format fastsafetensors` (GDS; registers by default) | **7.93–8.15 s** | 5.42–5.43 s |
| fastsafetensors without registration | **5.60–5.64 s** | 5.35–5.36 s |
| `--load-format safetensors` (vLLM default, no GDS) | 7.44–7.47 s | 7.44 s |

14B-shaped checkpoint (Qwen2.5-14B config, 29.5 GB in 8 shards, 2 reps; `vllm/vllm14b_sweep.jsonl`):

| vLLM "Loading weights took", 14B | P2PDMA | nvidia-fs |
|---|---|---|
| fastsafetensors (default) | **13.52–13.56 s** | 10.44–10.48 s |
| fastsafetensors without registration | **10.60–10.64 s** | 10.38–10.39 s |
| safetensors (no GDS) | 14.44–14.46 s | 14.45–14.47 s |

Against vLLM's non-GDS loader, the GDS loader on P2PDMA is 7% slower (7B) or 6% faster (14B) as shipped,
and 25% (7B) or 27% (14B) faster without the registration, the same gain it has on nvidia-fs (27–28%).
The added time is ~2.4 s (7B, 4 shards) and ~2.9 s (14B, 8 shards). Engine-ready time moves by the same ~2.4 s (29.8–30.6 s
vs 27.5 s). vLLM 0.34.0 (latest) uses the same `ParallelLoader` call but ships only CUDA 13 wheels, which
need a newer driver than this node's 570.

Loader-level measurements (survey venv, fastsafetensors 0.5.0, wheel libcufile 1.13.1.3):

| 7B checkpoint, 15.2 GB in 4 shards, untraced, 3 reps | registered (default) | `use_buf_register=False` |
|---|---|---|
| vLLM path (`ParallelLoader`), P2PDMA | 7.49–7.54 s | 5.61–5.65 s (**−25%**) |
| vLLM path, nvidia-fs | 5.42–5.44 s | 5.35–5.36 s |
| `SafeTensorsFileLoader`, all shards at once, P2PDMA | 5.88–6.36 s | 4.90 s (2.89 GiB/s, drive limit) |
| `SafeTensorsFileLoader`, nvidia-fs | 4.95 s | 4.90 s |

**GDSight on the real vLLM engine start** (unmodified vLLM, wheel tracer pointed at vLLM's own libcufile,
`VLLM_ENABLE_V1_MULTIPROCESSING=0`; `vllm/vllm_trace_*`): shard 1's registration (0–686 ms) precedes the
first read; shards 2 and 3 register while 20 and 24 reads are in flight; the device is idle for 945 ms
before shard 4's reads, which start 0.2 ms after its registration ends; reads move at 0.28 GiB/s during
registrations and 2.46 GiB/s otherwise. Without registration: no gap over 12 ms, 2.90 GiB/s throughout.
Traced weight loading 9.25 s vs 5.67 s.

**GDSight (P2PDMA, wheel tracer with buffer capture; `reg_timeline.py`), loader-level.** Each read is tied to the
registration that covers its buffer. vLLM path: shard 1's registration (0–684 ms) precedes the first
read; shard 4's reads start 0.2 ms after its registration ends, with the device idle for 942 ms before
it; 20 and 24 reads overlap shards 2 and 3's registrations. Across the run, reads move at 0.27 GiB/s
while a registration runs and 2.46 GiB/s otherwise. Without registration the longest gap with no read in
flight is 13 ms. All-at-once loader: reads at 0.25 GiB/s during registration vs 2.51 otherwise; 16 MiB
reads overlapping a registration take p50 889 ms vs 86 ms.

**Independent checks.** NVMe command bytes at the block layer: 0.19 GiB/s during registration vs 2.53
otherwise (no cuFile timing involved). Untraced registration cost from KvikIO (O1) matches the traced
cost (~0.2 ms/MiB), so the tracer does not inflate it. Thread snapshot (gdb, during registration 2): the
main thread in `mmap64` (libcuda) under libcufile's `gds_device_buffer::cufile_register`; 12 of 16
fastsafetensors reader threads waiting inside libcufile; 8 cuFile threads in `pread64`. Kernel stack
samples of the readers are almost all `futex` waits (user-space lock), not page or mmap-lock waits.

**What the other observers say.** runtime-check: PASS "Direct GDS in this run" for both settings.
gdscheck: P2PDMA supported. nvidia-fs counters: blind on P2PDMA. A profiler would show long
`cuFileBufRegister` calls, but not that they stall concurrent reads or which reads wait on them.

**Checks.**
- True: ✓ 3 reps per arm, both loaders, both transports; block-layer rate agrees; untraced arms only
  differ in the one setting.
- Novel: ✓ so far. fastsafetensors README, docs and issues: no mention of registration cost or P2PDMA
  (issue #28 is a registration error, not cost). NVIDIA GDS release notes, known issues and known
  limitations: nothing on registration cost on P2PDMA. NVIDIA's best-practices guide says registration
  is costly in general; it does not say it is transport-dependent or that it stalls concurrent reads.
- Not obvious: ✓ registration is the library default and costs nothing measurable on nvidia-fs; the
  same code loses a third of its load time on P2PDMA.
- Needs GDSight: partly. The slowdown and the long calls are visible without it. Per-op attribution
  shows the mechanism: which reads wait on which registration, the idle device before shard 4, and the
  read rate during registration.

**Mechanism, and what it is not.** The slowdown of overlapping reads is specific to fastsafetensors' read
pattern, not a general effect of registration on P2PDMA:
- A plain KvikIO reader (4 threads, 64 MiB reads into an already registered buffer) keeps 2.74 GiB/s while
  a 4 GiB buffer is registered in the same process (2.87 otherwise) and 2.87 when another process
  registers (`regstall_*.json`).
- First reads into a freshly registered 3.5 GiB buffer run at the drive limit (2.92 vs 2.92 GiB/s on the
  second pass), so it is not a first-touch cost (`first_touch.py`).
- During registrations fastsafetensors' reader threads spend under 35 ms per function in libcuda copy,
  sync, context and pointer calls (bpftrace, `fst_cudacalls.txt`); the stack samples show them waiting on
  a user-space lock inside libcufile. The lock is not named (stripped libraries).
The critical-path cost (the first and last shards' registrations, during which no read can start) does
not depend on that mechanism.

**Open.** Which libcufile lock fastsafetensors' reads wait on. Not tested yet: a real vLLM engine start,
larger models, more than one GPU.

**Data.** `fastsafetensors/`.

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
