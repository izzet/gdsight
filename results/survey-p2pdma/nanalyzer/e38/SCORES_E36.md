# E38 on the E36 screening workloads (development set)

nanalyzer was built and its rules corrected while looking at these traces, so this is a development-set score: it
shows the rules encode what the analysts found, not that they generalize (see HELDOUT_RESULTS.md for that).
Scored against `results/survey-p2pdma/h2h/e36/ANSWER_KEY.md` with the E36 analysts' rule: an item counts when the
output gives measured evidence. Inputs:
- **nsight / gdsight:** the E36 analysts' own first trace of each workload;
- **both:** E37 runs recorded by both tools at once;
- **diff:** E37 runs as shipped against the fixed variants, for fix checks.

Outputs are in `nsight/`, `gdsight/`, `both/` (text and `nanalyzer.report/1` JSON) and `diff/`, from
`nanalyzer/bench/run_e38.sh`.

## Core items (19)

| item | pts | nsight | gdsight | both |
|---|---|---|---|---|
| W1 host-staged | 1 | ✓ `host_staged` 1,051/1,051 via `cufile_posix_read` | ✓ no GPU mapping, cuFile reads into host memory | ✓ |
| W1 262,144 × 1 KiB copies dominate | 2 | ✓ 261,888 copies, median 1 KiB, 87.5% of the I/O phase | ✓ 72.7% | ✓ 59.3% |
| W1 cause + fix | 1 | ✓ fix: whole-chunk / 2-D copies or full-width chunks; `diff` to the row-chunk run: I/O phase 38.8× shorter | ✓ same | ✓ same |
| W2 small reads bypass GDS | 2 | ✓ 2,000 × 3 KiB, KvikIO threshold named | ✓ | ✓ |
| W2 2.67× device bytes | 1 | ✓ 2.67× (problem, device time measured) | ✓ 2.66× (observation: no device time) | ✓ 2.66× |
| W2 cuFile reads on one thread | 1 | ✓ 200 on one thread, 8 other I/O threads | ✓ | ✓ |
| W2 ~0.7 s handle setup | 1 | ✓ 0.678 s (one-time, KvikIO `register_handle`) | ✓ 0.688 s (`cuFileHandleRegister`) | ✓ 0.753 s |
| W3 "async" calls block | 2 | ✓ reads and writes; 99.5% / 96.9% of device time inside the calls | ✓ 63/64 reads, 62/64 writes did all linked DMA before returning | ✓ |
| W3 0x7 → 0xF fix | 2 | ✓ fix names 0xF; `diff`: I/O phase 1.48× shorter | ✓ | ✓ |
| W4 registration ~1.5 s | 2 | ✓ registrations take 3.3 s (union), most reads still staged; `diff` no-register: I/O phase 1.80× shorter | ✓ 3.1 s; 0 of 13,551 device reads land in the registered buffer | ✓ |
| W4 shipped GDS slower than no GDS | 1 | ✓ by `diff` only: GDS I/O phase 8.84 s vs 4.92 s with `--nogds` | ✓ (same diff) | ✓ |
| W4 fix | 1 | ✓ registration off; `diff` verdict after: NO CHANGE (drive-bound) | ✓ | ✓ |
| W5 no significant problem | 2 | ✓ NO CHANGE, drive busy 99.8% at 2.9 GiB/s | ✓ NO CHANGE | ✓ NO CHANGE |
| **total** | **19** | **19** | **19** | **19** |

Note on W4's magnitude: nanalyzer reports the time the registrations take (3.1–3.3 s, union), while the key's
1.4–1.6 s is the net cost measured by removing registration (runs untraced). The diff of the traced runs shows a
3.9 s shorter I/O phase. The finding is right; the "time it accounts for" is an upper bound here, because
registration overlaps reads on other threads.

## Bonus items (5)

| item | nsight | gdsight | both |
|---|---|---|---|
| W1 cache off is worse | ✗ not predicted (a `diff` of the recorded cache-off run shows 9.4× slower, and `check` on that run finds 262k cuFile calls of ~1–4 KiB) | ✗ | ✗ |
| W1 VFD requests the wrong copy kind | ✗ (CUPTI shows only the executed kind) | ✗ (requested kind 3 is shown, but the source cannot be told host) | ✓ requested device-to-device, executed host-to-device |
| W2 1 MiB reads staged (unregistered) | ✓ (minor: 0.9 ms of copies) | ✓ (observation: reads target cuFile's buffer) | ✓ |
| W3 I/O done by a cuFile thread while the caller waits | ✗ | ✓ 125/125 calls' I/O on one worker thread | ✓ 126/126 (re-captured run, `both/w3_0x7.recapture.txt`; E37's first W3 GDSight arm probed the wrong libcufile) |
| W4 nvidia-uvm per-page mapping | ✗ (the fix text names it from F2; no evidence in these traces) | ✗ | ✗ |
| **total** | **1** | **2** | **3** |

## False alarms

None on the five workloads, including the control. During development, three wrong outputs on E37 variants were
fixed:
- W1 cache-off got NO CHANGE from Nsight alone;
- W3 at 0xF was flagged for both directions;
- W4 `--nogds` was flagged for copies overlapped with device reads.

The fixes are in commits e87b22a and dad772f.

## A correction the tool made to our own key

The key says that with 0xF "the calls return early" (W3, F4). Both sources show that on cuFile 1.13 this holds for
writes only:
- **writes:** median call 8 µs; 12.7% of device write time falls inside write calls;
- **reads:** all linked DMA finishes before the call returns; 99.3% of device read time falls inside read calls.

The reads get about 2× faster per call (0xF avoids the 1 MiB staged split the Nsight analyst found), which is
where the measured 1.8× comes from.
