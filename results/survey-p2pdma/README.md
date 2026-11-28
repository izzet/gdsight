# GPU I/O libraries on the PCI P2PDMA transport

Seven libraries that read storage into GPU memory, run the way their documentation shows, on the kernel PCI
P2PDMA transport (CUDA 12.8+) and, for comparison, on the nvidia-fs transport. Each run is checked two ways:
`gds-diag runtime-check` answers whether the run used GDS at all, and GDSight attributes each read to its
data path, its device commands and its cost.

Node: Chameleon `liqid07` (A100-PCIE-40GB, one Samsung MZ1LB3T8HMLA NVMe, ext4 `data=ordered`, ~2.9 GiB/s),
driver 570.211.01, CUDA 12.8.2, cuFile 1.13.1.3 (1.14.1.1 in the vLLM environment). The transport is chosen
per run: the installed `cufile.json` (P2PDMA), or a copy with `use_pci_p2pdma: false` through
`CUFILE_ENV_PATH_JSON` (nvidia-fs). Cold page cache before every run; three reps unless noted.

[`FINDINGS.md`](FINDINGS.md) has one card per result with the evidence and four checks: true (every rep,
and a count that does not come from GDSight agrees), novel (not documented), not obvious, and whether it
needs per-operation attribution.

## Results

| | library | result |
|---|---|---|
| **F2** | cuFile registration, vLLM | On P2PDMA, `cuFileBufRegister` costs ~0.2 ms/MiB (0.75–0.82 s for 4 GiB; nvidia-fs 0.03 s): nvidia-uvm maps the GPU buffer into the process one 4 KiB page at a time (`vm_insert_page` in `uvm_va_range_device_p2p_map_cpu`) while holding `mmap_lock` and the UVM VA-space lock for write. Batching it with `vm_insert_pages` (a 59-line patch, measured) halves it. vLLM's `--load-format fastsafetensors` registers each shard by default: 7B loads in 7.9–8.2 s, against 5.6 s without registration and 7.4 s without GDS; 6.9 s with the patched driver. |
| O1 | KvikIO | `cuFileBufRegister` costs ~13x more on P2PDMA (200 ms for 1 GiB vs 15 ms), growing with the buffer. |
| C1 | PyTorch `GdsFile` | Healthy: unaligned safetensors offsets load at the drive limit through cuFile's parallel staging. Registering per tensor costs 1.8x (P2PDMA) and 1.3x (nvidia-fs), as the docs' advice implies. |
| C2 | cuDF | `read_parquet` puts KvikIO in compatibility mode (no GDS) by default; turning GDS on makes every read direct, with no throughput change at this drive's limit. |
| C3 | KvikIO | The paper's case holds on P2PDMA: 2,000 sub-threshold 3 KiB reads bypass GDS and amplify 2.67x at the device. runtime-check passes the run; per-op attribution names the reads and confirms the fix. |
| C4 | NIXL | The paper's case holds on P2PDMA: misaligned 2,560 B KV reads amplify 3.2x; the packed layout reads at 1.00x and raises goodput from 1.65 to 2.59 GiB/s. |
| O2 | DALI | The GPU numpy reader leaves the drive idle 19–25% of an epoch, at batch boundaries, for every thread, batch and prefetch setting tried; per-file setup accounts for a third of the idle time. |
| F3 | GDSight | Limitation: on kernel 6.8 every uprobe hit takes `mmap_lock` for read, so while a P2PDMA registration holds it for write, traced readers stall (0.19 vs 2.88 GiB/s untraced). Registration effects are read from untraced block-layer timelines. |
| F1 | KvikIO | Withdrawn: a 2.9x gap from not registering the buffer was a timing artifact in the first version of the reader. |

## How runs were traced

- Tracer: DataCrumbs with the GDSight plugins (`external/datacrumbs`, branch `feat/cufile-wheel`). PyTorch,
  KvikIO, fastsafetensors and vLLM load the libcufile from the `nvidia-cufile-cu12` wheel rather than the
  CUDA toolkit's, and uprobes attach to one file, so those runs use the `izzet-gdstrace-node-wheel` host
  config, which probes `/var/lib/gdsight/libcufile-wheel.so`, a link to the wheel's library. NIXL and DALI
  load the toolkit's libcufile and use `izzet-gdstrace-node-pcidma`.
- The cuFile plugin records each read's buffer address and `cuFileBufRegister`/`cuFileBufDeregister`, so a
  read can be tied to the registration that covers it.
- On P2PDMA cuFile issues its direct reads as `O_DIRECT` `pread`s into GPU memory, sometimes on its own
  worker threads. `tools/op_table.py` counts a `pread` inside a `cuFileRead` (same thread, or a worker
  thread reading inside the op's 4 KiB-rounded range while it is in flight) as part of that op, so a direct
  read is never reported as a POSIX bypass.
- DataCrumbs' trace writer stores the thread id in `pid` and the process id in `tid`; the tools read the
  thread from `pid`.

## Files

| path | what |
|---|---|
| `kvikio/`, `kvikio-ragmix/`, `fastsafetensors/`, `vllm/`, `pytorch/`, `cudf/`, `nixl/`, `dali/` | traces (`*.pfw.gz`), per-op tables (`*.optable.json`), timelines, untraced sweeps (`*.jsonl`), logs |
| `workloads/survey/` | the workload drivers and sweeps |
| `tools/trace_cmd.sh` | trace one command with a tracer install, cold cache |
| `tools/op_table.py` | per-op table: direct, staged or host-staged cuFile reads, POSIX reads, device commands by address |
| `tools/reg_timeline.py` | buffer registrations against reads: critical path, read rate during registration |
| `tools/inflight.py` | reads in flight over time, gaps, time in other cuFile calls |

## Not covered

One GPU and one drive: transport throughput is not compared beyond what the drive allows. Not tested:
more than one GPU (vLLM uses GDS only at TP=1), IOMMU on, writes, models larger than 14B.
