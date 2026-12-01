# E38 held-out results (scored against HELDOUT_EXPECTATIONS.md, commit 7b8f50e)

Each row records nanalyzer's output on its first run on that case, before any change made after seeing it. Fixes
made afterwards are listed separately with the commit that made them; a case fixed after it was seen no longer
counts as held out.

| case | mode | first-run verdict | expectation | met? |
|---|---|---|---|---|
| pipe_threads | nsys | NO CHANGE, drive busy 84.5% at 2.5 GiB/s; median step stall 0.1% | stall below pipe_prefetch's 47.9%, shorter I/O phase, no saturation | met (`diff`: I/O phase 3.43 → 2.69 s, U 69% → 60% over the phase, median step 0.1%) |
| pipe_threads | gdsight | NO CHANGE (GPU compute not recorded) | same | met |
| pipe_threads | both | NO CHANGE, drive busy 83.5% | same | met |
| pipe_small | nsys | ACT: GPU waits 95.8% of each step, mostly in io_library | `posix_path_reads` and a large per-step stall | half: stall found, `posix_path_reads` missing |
| pipe_small | gdsight | ACT: "cuFile driver / handle setup takes 0.961 s (100% of the I/O phase)" | same | not met: wrong verdict |
| pipe_small | both | ACT: GPU waits 96.6% of each step, mostly in io_library | same | half: `posix_path_reads` missing |

Why pipe_small missed: every read goes down the POSIX path, so the process makes no cuFile data call. The
POSIX-path rule required a process that "otherwise uses cuFile", and the operation table only looked for POSIX reads
in processes with cuFile data calls; from GDSight, the I/O phase then shrank to the handle registration.

### Fix after seeing pipe_small (pipe_small no longer counts as held out)

A process counts as using GDS when it makes any cuFile call (driver open, handle or buffer registration) or emits a
GDS I/O library's ranges, not only cuFile data calls. After the fix: nsys ACT (stall 95.8% of each step) with
`posix_path_reads` (196,608 reads of median 4 KiB, 57% of the I/O phase); gdsight ACT with `posix_path_reads`; both
ACT (stall 96.6%). The E36 verdicts did not change.

## Second batch (first run 2026-11-30 ~10:40 UTC, no rule changes since ca321c5 except b3ba566, a reader memory change)

| case | mode | first-run verdict | expectation | met? |
|---|---|---|---|---|
| vload_fst | nsys | INCONCLUSIVE: no GPU I/O work | ACT, `buffer_registration`, reads staged | not applicable: the capture recorded no CUDA and no NVTX (vLLM loads in a forked engine process; the standard capture lacked `--trace-fork-before-exec=true`). INCONCLUSIVE is the safe answer |
| vload_fst | gdsight | ACT: 4 registrations take 3.1 s, most registered reads still staged | same | met |
| vload_fst | both | ACT: same (3.2 s) | same | met |
| vload_noreg | nsys | INCONCLUSIVE | no registration problem; shorter I/O phase | not applicable (same capture gap) |
| vload_noreg | gdsight | NO CHANGE (drive 2.9 GiB/s) | same | met; `diff` of the GDSight traces: I/O phase 15.4 → 11.0 s (1.40×), registration problem gone |
| vload_noreg | both | NO CHANGE (drive busy 99.7%, 2.9 GiB/s) | same | met |
| vload_st | nsys | INCONCLUSIVE | no cuFile rule fires | not applicable |
| vload_st | gdsight | ACT: 515 small copies of median 7 KiB take 6.5 s (52%) | NO CHANGE or a copy finding, not a GDS finding | met as stated, but the copy time is wrong: it is `cudaMemcpy` call time, which includes waiting (the combined run measures 0.29 s, 2.2%) |
| vload_st | both | NO CHANGE (drive busy 58.9%) | same | met |
| lmc_0x7 | nsys | ACT: stream reads (170) and writes (496) hold the caller, 85% of the I/O phase | `async_blocking` for reads and writes | met; plus a noisy `pipeline_stall` ("GPU waits 100% of the run") on a process with negligible kernels |
| lmc_0x7 | gdsight | ACT: same, 86%; 170/170 reads and 495/496 writes did all linked work before returning, on one cuFile worker thread | same | met; plus `small_copies` "735 copies take 6.5 s", again call time that includes waiting (CUPTI: 0.018 s) |
| lmc_0xF | nsys | ACT: reads (678) and writes (496) hold the caller, 67% | reads only or none; smaller share than 0x7 | not met: writes flagged. Smaller share: yes (67% vs 85%) |
| lmc_0xF | gdsight | ACT: same, 68%; 636/734 reads and 437/496 writes did all linked work before returning | same | not met, same way |
| f5big | nsys | ACT: 4,194,048 small copies of median 1 KiB, 87% of the I/O phase; 16,686/16,686 cuFile calls host-staged | `small_copies` dominating, host-staged reads | met |
| f5big | gdsight | ACT: same, 71% | same | met |
| f5big | both | ACT: same, 59% | same | met |

On lmc_0xF, the two sources agree with each other and disagree with the expectation. In LMCache's server, the
stream writes still complete inside the calls with 0xF (Nsight: 88% of device write time falls inside the write
calls). In W3's microbenchmark they return early (12.7%). The expectation extrapolated W3 to LMCache, and the data
says that does not hold. Round 2 still gets faster with 0xF (14.0 → 4.7 s, client), and the share of the I/O phase
held in stream calls falls from 85% to 67%.

**Speed** (WSL, 8 cores, one thread):

| trace | events | read | analyze | max RSS |
|---|---|---|---|---|
| f5big nsys | 9.2 M | 32.5 s | 37.8 s | 1.7 GB |
| f5big gdsight | 4.3 M | 4.6 s | 36.7 s | 1.0 GB |
| f5big both | 19.5 M | 45.6 s | 36.8 s | 3.2 GB |
| vLLM / LMCache nsys | ~1 M | — | — | 4–15 s in total, 0.2–0.5 GB |

The ~37 s of analysis on f5big is not proportional to the work. It is the operation lookup by thread, which scans
back up to 60 s per event (fixed below).

**Tally of first runs** (8 scored cases × modes, not counting capture gaps):
- **met:** 13;
- **met with a wrong magnitude:** 1 (vload_st gdsight);
- **not met:** 2 (lmc_0xF nsys and gdsight; the expectation looks wrong);
- **extra noisy findings:** 2 (pipeline_stall on the LMCache server; GDSight-only copy time on LMCache).

### Fixes after seeing the second batch (the affected cases no longer count as held out)

1. INCONCLUSIVE names the capture option when an Nsight report has no CUDA or NVTX records at all:
   `--trace-fork-before-exec=true` for work in forked workers. That is the vLLM case, and vLLM's profiling guide
   uses that option.
2. `small_copies` measures where the copy time goes: the size at which half of it is reached.
   - When large copies hold it and neither CUPTI copies nor device timing are recorded, the finding is an
     observation, not a small-copy problem.
   - lmc_0x7 / vload_st, GDSight only: 735 / 515 copy calls, median 12–13 µs. Half the time is in copies of 130 MB or
     more (two 1 GiB copies take 0.47 s each), likely from memory-mapped safetensors files where the copy is the
     file read.
   - vload_st gdsight is now NO CHANGE.
3. `pipeline_stall` judges only processes whose GPU computes for at least the gate's share of their windows. The
   LMCache server's finding is gone.
4. The operation lookup on a thread is bounded by that thread's longest operation, not a fixed 60 s. f5big
   GDSight-only analysis: 36.7 s → 2.3 s.

The E36 verdicts and the pipeline verdicts did not change. lmc_0xF stays "not met": the tool's per-direction evidence
is consistent across both sources, and the expectation was the part that was wrong.

## Third batch: vLLM loads re-recorded with `--trace-fork-before-exec=true` (`~/corpus/e37fork`, first run)

| case | mode | first-run verdict | expectation | met? |
|---|---|---|---|---|
| vload_fst | nsys | ACT: 4 registrations take 3.25 s, most reads still staged (841 staged GDS reads) | ACT, `buffer_registration`, reads staged | met (process `VLLM::EngineCore`) |
| vload_fst | both | ACT: same, 3.16 s, "most registered reads still staged" | same | met |
| vload_noreg | nsys | NO CHANGE: drive busy 99.7% at 2.9 GiB/s | no registration problem; shorter I/O phase | met; `diff` vload_fst → vload_noreg (Nsight): I/O phase 11.5 → 7.3 s (1.58×) |
| vload_noreg | both | NO CHANGE, same | same | met |
| vload_st | nsys | INCONCLUSIVE | no cuFile rule fires | not applicable: even with fork tracing, the engine process has only 3 CUDA runtime calls recorded (CUDA tracing did not take in that process; GDSight sees 515 `cudaMemcpy` calls) |
| vload_st | both | NO CHANGE (drive busy 58.7%); copies observation: half the copy time in copies of 130 MB or more | same | met |

With fork tracing, Nsight alone reaches the same vLLM diagnosis as GDSight. The registration cost on the critical path
(F2) shows in all three modes, and so does removing it: the I/O phase is 1.4–1.6× shorter.

## Fourth batch: real applications from earlier cards (expectations 0ab9a36; first run, no rule changes)

Recorded in `~/corpus/e37b4` with fork tracing. The DeepSpeed Nsight-only arm hung and was killed at the 30-minute
timeout; the same capture run inside GDSight took 109 s.

| case | mode | first-run verdict | expectation | met? |
|---|---|---|---|---|
| dali_gds | nsys | ACT: 134 buffer registrations take 0.10 s (5.4%); drive busy 80.2% at 2.1 GiB/s; staging minor (6 ms) | NO CHANGE with device busy ~75–80%, or ACT on DALI's per-batch setup; no route or amplification problem | partly: the drive and no route problem as expected, but the top finding (buffer registration, just over the gate) was not anticipated |
| dali_gds | gdsight | ACT: 4,160 POSIX reads of median 118 B (8.5%) | same | met: these are O2's per-file header reads. The fix text (KvikIO's threshold) does not fit DALI |
| dali_gds | both | ACT: the same header reads (8.5%); drive busy 78.7% | same | met (same fix-text caveat) |
| ds_gds | nsys | INCONCLUSIVE | `pipeline_stall` / `device_bound` with the device as the main layer | not applicable: the capture hung |
| ds_gds | gdsight | NO CHANGE; drive reads 627 MiB/s over the 37.6 s I/O phase; registration 0.43 s (1.2%) | same | partly: registration and route as expected; GDSight records no GPU compute, so the stall cannot be measured |
| ds_gds | both | NO CHANGE; drive busy 20.9% | same | not met. CUDA tracing did not take in the DeepSpeed process (no kernels or copies recorded, as in vload_st), so no stall could be measured. The device measure counts only read requests issued by the process, so DeepSpeed's write-back through libaio is left out, as is the 41 s span with initialization. C10 measured the steady step as drive-bound |
| it_cufile | nsys | NO CHANGE: drive busy 94.8% at 2.8 GiB/s; registration 0.24 s (4.6%) | no registration problem above the gate; NO CHANGE, drive busy | met |
| it_cufile | gdsight | NO CHANGE | same | met |
| it_cufile | both | NO CHANGE, drive busy 94.8% | same | met |

**Weaknesses this batch shows** (none fixed yet):
1. `device_bound` and the I/O phase are process-scoped. Write-back issued from kernel context and long
   initialization dilute them.
2. Nsight's CUDA tracing silently failed in two of the eight processes it was asked to trace (vLLM safetensors,
   DeepSpeed). nanalyzer reports the missing capability but cannot recover it.
3. `posix_path_reads` gives KvikIO advice to a non-KvikIO library.

**Overall held-out tally after four batches** (first runs, scored mode-cases):
- **met:** 23, plus 1 met with a wrong magnitude;
- **partly met:** 4 (2 on pipe_small, 2 in batch 4);
- **not met:** 4 (pipe_small gdsight; lmc_0xF ×2, where the expectation was wrong; ds_gds both);
- **not applicable:** 5 (capture gaps, all answered INCONCLUSIVE).

Batches: (1) met 3, partly 2, not met 1; (2) met 10 + 1 with a wrong magnitude, not met 2, not applicable 3;
(3) met 5, not applicable 1; (4) met 5, partly 2, not met 1, not applicable 1.

### Fixes after seeing the fourth batch (ds_gds and dali_gds no longer count as held out)

1. `device_bound` judges the device as a device: all requests in the I/O phase, reads and writes, whoever issued
   them, with the read/write split and the share issued by the process. It used to count only the process's
   reads.
   - ds_gds both: drive busy 48.1% of the 41 s phase (23.2 GiB read, 14.2 GiB written, 98.8% issued by the
     process), against 20.9% before.
   - The phase still includes about 20 s of initialization, and with no CUDA records the stall cannot be judged, so
     the verdict stays NO CHANGE with its "not recorded" qualifier.
2. `posix_path_reads` gives KvikIO's threshold advice only when the reads come from KvikIO. Otherwise (DALI's
   header reads) it says to read headers once or batch them.

No change on the E36 verdicts, the pipeline cases or it_cufile.

### Regression guard

`nanalyzer/bench/regress.sh` re-checks the verdict and the leading rule on 32 recorded runs: the E36 development
set, plus E37 cases whose verdicts were reviewed. Its first run caught a regression. The fix that excluded the
LMCache server from `pipeline_stall` also excluded pipe_small, a real pipeline whose GPU computes only ~3% because
it is starved. A process that marks steps with NVTX is now always judged; the compute share applies only without
steps. 32 of 32 pass.

## Fifth batch: write paths and Zarr (expectations bb962fc; first run, no rule changes)

Recorded in `~/corpus/e37b5`. The first FastPersist run failed, because the per-case reset removed its output
directory. It was re-recorded with a reset that recreates the directory (`~/corpus/e37b5fp`).

| case | mode | first-run verdict | expectation | met? |
|---|---|---|---|---|
| makani_gds | nsys | ACT: "26 of 26 cuFile calls read through host memory" (97.8%) | NO CHANGE at the drive's write rate; no route problem | not met: false alarm (see below) |
| makani_gds | gdsight | NO CHANGE; drive 861 MiB/s; 14 large writes with P2P mappings | same | met |
| makani_gds | both | ACT: the same false alarm as nsys | same | not met |
| fp_gds | nsys | INCONCLUSIVE | a copy finding (GPU → host → GPU round trip) above the gate | not applicable: CUDA tracing did not take in the DeepSpeed process, as in ds_gds |
| fp_gds | gdsight | NO CHANGE; copies observation (428 copies, half the time in copies of 64 MiB or more) | same | not met: the round trip is reported, but as an unquantified observation |
| fp_gds | both | NO CHANGE; copies 0.32 s, 4.7% of the phase, just under the gate | same | not met: found but below the gate. O6 measured the GDS mode as 16% slower than aio; the copies' own time is less than that, and the rest of the difference is not attributed |
| zarr_gdsstore | nsys | NO CHANGE; setup 0.72 s reported as a one-time cost (48.5%); drive busy 69% | driver open as setup inside the I/O phase; reads one at a time | partly: the setup cost was found, with the right size, but as one-time. It precedes the first cuFile call, inside Zarr's first read, so it is one-time to the operation table. The serial reads were not reported: no rule looks at queue depth on one thread when no other thread does I/O |
| zarr_gdsstore | gdsight | NO CHANGE; setup 0.68 s one-time | same | partly, as above |
| zarr_gdsstore | both | NO CHANGE; setup 0.77 s one-time; drive busy 67.7% | same | partly, as above |

**The makani false alarm.** HDF5's GDS VFD writes 14 slabs of 303 MB with cuFile. They take cuFile's
`cufile_unaligned_write` path with P2P mappings (4,593), and a few small `cufile_posix_write` steps handle the
unaligned edges and the 12 metadata writes of 8–292 B. nanalyzer classified any call containing a
`cufile_posix_*` sub-range as host-staged. The rule also said "read" for writes.

**Tally after five batches:**
- **met:** 24, plus 1 met with a wrong magnitude;
- **partly met:** 7;
- **not met:** 8;
- **not applicable:** 6.

### Fix after seeing the fifth batch (makani_gds no longer counts as held out)

A call is host-staged on Nsight's evidence only when cuFile's `cufile_posix_*` sub-ranges carry at least half of
it, or when there is no GPU-direct evidence at all. `cufile_unaligned_*` counts as GPU-direct evidence, and the rule
no longer says "read" for writes.
- makani_gds is now NO CHANGE in nsys and both modes: drive busy 88% at 837 MiB/s, its write rate.
- W1's host-staged reads still classify (82% of their time in `cufile_posix_read`).
- The regression table, now 34 runs with Makani, passes.

Not fixed (would need new rules, not corrections):
- FastPersist's round-trip copies fall below the gate;
- Zarr GDSStore's one-at-a-time reads are not reported.

### New rule after the fifth batch (written after seeing zarr_gdsstore, so it is not a held-out result)

`serial_reads`: when no two GDS reads of a process overlap, the device's idle time while reads are in flight is the
cost (submission, mapping and completion of each read before the next starts).
- zarr_gdsstore: ACT, 272 reads one at a time, the drive idles 0.08–0.10 s while they are in flight (10–12% of the I/O
  phase). C11 measured zarr-kvikio's 8-wide reads at about 15% less span than GDSStore's.
- A first version counted all idle time between reads and fired on W1 and on pipe_hidden, where copies and compute
  fill those gaps. The regression table caught it.
- 35 of 35 regression runs pass.
