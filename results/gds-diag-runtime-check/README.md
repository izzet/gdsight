# gds-diag `runtime-check`: validation

Run on 2026-11-24 on a Chameleon CHI@TACC `compute_liqid` node (`liqid07-grc`): A100-PCIE-40GB, Samsung
MZ1LB3T8HMLA NVMe (`nvme1n1`, ext4 `data=ordered`), CUDA 12.6, GDS 1.11.1, nvidia-fs 2.28.4, the
nvidia-fs route active and P2PDMA not configured. `runtime-check` is the prototype in
`external/nvidia-magnum-io` (`izzet/nvidia-magnum-io`, branch `feat/gdsight-runtime-check`, commit `ce43d68`).

Five workloads, each run as a user (`plain`) and as root with `--kernel-trace` (`ktrace`), with the page cache
dropped before every run (`run_runtime_check.sh`). HDF5: 64 MiB, 256 KiB chunks. `gdsio`: 1 GiB in 1 MiB reads.

| Workload | nvidia-fs reads | `nvfs_get_p2p_dma_mapping` | `filemap_read` | Device MiB | Verdict |
|---|--:|--:|--:|--:|---|
| HDF5, chunk cache on | 0 | 0 | 296 | 64.1 | WARN: host-staged although the nvidia-fs route is active |
| HDF5, chunk cache off | 256 | 256 | 40 | 65.1 | PASS: direct GDS |
| HDF5, contiguous | 72 | 72 | 34 | 64.1 | PASS: direct GDS |
| `gdsio -x 0` (GPU direct) | 1024 | 1024 | 34 | 1024.0 | PASS: direct GDS |
| `gdsio -x 1` (CPU only) | 0 | 0 | 19 | 1024.0 | WARN: host-staged although the nvidia-fs route is active |

Kernel-function columns come from the `ktrace` runs; the `plain` runs reach the same verdicts from the
nvidia-fs counter alone (`summary.txt`). The direct-read counts equal the `nvfs_io` counts GDSight attributes
per operation for the same workloads (`results/xlayer/hdf5-gds.md`).

`gds-diag mount-check` passes this path. Only the runtime check shows that the HDF5 run with the chunk cache
never used the direct route, and, because the route is active, that the cause is the application.

## On the PCI P2PDMA route (`p2pdma-liqid07/`)

Run on 2026-11-28 on the same node after the move to driver 570.211.01, CUDA 12.8.2 and cuFile 1.13.1.3 with
the P2PDMA route enabled (`chameleon/enable_p2pdma.sh`; see `results/p2pdma/liqid07/`), with
`runtime-check` at `21328f6` (recorded in the JSON files). Eight workloads (the HDF5 cases on both VFD
forks, and `gdsio`), each `plain` and `ktrace`, three reps, page cache dropped before every run
(`p2pdma-liqid07/run_runtime_check_p2pdma.sh`).

| Workload | `pci_p2pdma_map_segment` | `iomap_dio_rw` | `filemap_read` | Device MiB | `ktrace` verdict |
|---|--:|--:|--:|--:|---|
| HDF5 hpc-io / nv-legate, chunk cache on | 0 | 0 | 304–327 | 64.0 | WARN: host-staged although the direct route is active |
| HDF5 hpc-io / nv-legate, chunk cache off | 256 | 257 | 48–71 | 65.0 | PASS: direct GDS |
| HDF5 hpc-io / nv-legate, contiguous | 68 | 69 | 42–65 | 64.0 | PASS: direct GDS |
| `gdsio -x 0` (GPU direct) | 1024 | 1024 | 34 | 1024.0 | PASS: direct GDS |
| `gdsio -x 1` (CPU only) | 0 | 1024 | 19 | 1024.0 | WARN: host-staged although the direct route is active |

All 24 `ktrace` runs give the expected verdict, identical across reps. The nvidia-fs read counter is 0 in
every run on this route, so the 24 `plain` runs report "not enough evidence" (INFO) and ask for
`--kernel-trace`, rather than guessing. `iomap_dio_rw` alone does not separate the cases on this route:
`gdsio -x 1` reads `O_DIRECT` into host memory, and cuFile's direct reads are `O_DIRECT` too; the P2P
mapping count does. One wording fix came out of this run (`acd1d86`): when nvidia-fs statistics are already
enabled, the inconclusive verdict now asks only for the kernel trace.

Files: `p2pdma-liqid07/summary.csv` (one row per run, from `rc_summary_p2pdma.py`), `runs/*.json`
(`runtime-check --json`), `runs/*_ktrace.txt` (one human-readable report per workload), `run_log.txt` (end
times only: its `exit=` is the status of `date`, not of the run; the JSON files have the workloads' exit codes).

Files (nvidia-fs route): `rc_<workload>_<plain|ktrace>.json` (`runtime-check --json` output), `summary.txt`, `rc_summary.py`,
`run_runtime_check.sh`.
