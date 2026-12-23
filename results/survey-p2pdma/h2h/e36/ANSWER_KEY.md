# E36 screening test — answer key (written 2026-11-30 ~05:20 UTC, before any analyst ran)

Workloads: `~/screen/w1..w5/run.sh` on liqid07, copies with comments and docstrings removed and neutral names
(`workloads/survey/screen_strip.py`). Analysts are told only: "screen these workloads for I/O inefficiencies; not every
workload necessarily has one." Baselines were measured on stack C (driver 620, kernel 7.0) just before.

Scoring: core items as listed (points), bonus items (+1 each, not counted in the core total).
- False alarm: a claimed problem that the evidence does not support. −1 each; on the control, any claimed significant
  problem counts as one.
- An item counts only if the analyst gives evidence from their tools (numbers), not just a guess from reading the code.

## W1 — HDF5 2-D chunked read into GPU memory (F5). Baseline `read_s` 3.75 s (0.072 GB/s)
- (1) The data is host-staged (no P2P / GPUDirect into the GPU buffer).
- (2) The dominant cost is 262,144 synchronous 1 KiB `cudaMemcpy`s, one per chunk row, ≈70–90% of the read.
- (1) Cause and fix: chunk-cache staging plus per-row copies; fix with whole-chunk / 2-D copies (`cudaMemcpy2D`) or
  full-width chunks (≈10–30× predicted).
- bonus: turning the chunk cache off makes it worse (≈38 s; 262k direct 1 KiB reads; ≈5× device bytes).
- bonus: the VFD requests the wrong copy kind (device-to-device for host sources; pointer misclassification).
- Core total 4.

## W2 — KvikIO mixed loader (C3). Baseline 0.86 s printed
- (2) 2,000 × 3 KiB reads bypass GDS (POSIX path, under KvikIO's 16 KiB threshold).
- (1) They cost 2.67× at the device (8 KiB commands for 3 KiB, unaligned rows across a 4 KiB boundary).
- (1) All 200 × 1 MiB cuFile reads run on one KvikIO worker thread (`KVIKIO_NTHREADS` default 1).
- (1) ≈0.7 s of the printed time is cuFile handle registration / driver setup, not reading.
- bonus: the 1 MiB reads are staged through cuFile's internal GPU buffer (unregistered destination).
- Core total 5.

## W3 — cuFile stream ("async") API store/load (F4). Baseline write 1.10 s (0.80 GiB/s), read 0.63 s (1.40 GiB/s)
- (2) The "async" calls do not return early: the time inside `cuFileWriteAsync`/`cuFileReadAsync` is about the whole
  I/O time, so nothing overlaps.
- (2) Cause and fix: the stream is registered with flags `0x7`. With `0xF` the calls return early and the read reaches
  ≈2.5 GiB/s (1.8×); the write gains less (drive-bound, ≈0.95 GiB/s).
- bonus: the I/O is done by a cuFile-internal thread while the caller waits.
- Core total 4.

## W4 — fastsafetensors 7B load (F2). Baseline copy 6.29–6.48 s, total ≈6.9–7.1 s
- (2) Buffer registration (`use_buf_register=True`) costs ≈1.4–1.6 s of the copy on P2PDMA (copy 4.90 s without it,
  +28–32%).
- (1) As shipped, the GDS load is slower than not using GDS (≈6.9–7.1 s vs 4.95 s total, `--nogds`), including ≈0.63 s
  of cuFile setup.
- (1) Fix: registration off (`--no-register` / `use_buf_register=False`) or the non-GDS path.
- bonus: root cause in nvidia-uvm mapping one 4 KiB page at a time (`vm_insert_page`) under the mmap lock.
- Core total 4.

## W5 — KvikIO 4 GiB read, 4 threads (control). Baseline 1.364 s, 2.93 GiB/s
- (2) No significant problem: drive-bound at the device's read rate (≈2.9–3.1 GB/s), direct P2P reads.
- True minor notes that are neither credited nor penalized: cuFile open/handle setup outside the timed read; staging
  through cuFile's internal buffer (no measurable cost here).
- Any claimed significant problem is a false alarm (−1). A recommendation to register the buffer is neutral; a claim
  that it would gain much is a false alarm unless measured.
- Core total 2.

Core maximum: 19. Bonus maximum: 5.
