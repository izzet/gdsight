# E39 plan: does GIOmeter help agents optimize GPU I/O? (written before any agent result)

## Question
Given the same optimization task, contract, benchmark and budget, do agents with GIOmeter reach a faster correct
version, sooner and with more targeted changes, than agents with Nsight Systems, with GDSight + gds-diag, or with both
of those but no GIOmeter?

## Arms (fresh agents, one toolset each; Opus 5.5 general-purpose subagents, ssh to liqid07)
| arm | tools |
|---|---|
| N  | Nsight Systems 2026.5.2 + NVIDIA's skill pack (told to read it first), online docs |
| G  | GDSight tracer + op_table.py + gds-diag (incl. runtime-check), script headers as docs |
| NG | N + G, no GIOmeter |
| M  | NG + GIOmeter (told to read its README first; source off limits) |
M vs NG isolates what GIOmeter adds; N and G repeat E36's arms. No no-tool arm (budget); noted as a gap.

## Tasks (node: ~/e39/tasks; data on /mnt/nvme1/e39, read-only)
- kv: KvikIO loader, 200 x 1 MiB blocks + 2000 x 3 KiB rows (64 KiB stride) from a 1.25 GiB random file into two
  GPU arrays; SHA-256 of both arrays checked. Baseline bench median 0.880 s (0.869-0.881).
- h5: HDF5 2.3 + GDS VFD reader of a 256 MiB chunked 2-D float dataset into cudaMalloc memory; every value checked
  (H5R_FULLCHECK=1). Input file must be read as is (no rechunking). Baseline 3.75 s (3.74-3.76).
Both derive from E36's W2 (C3) and W1 (F5). Home advantage: GIOmeter's rules were developed on those workloads (E36
development set), so M's tool already knows these problem classes; generality is E38's held-out evidence, not this.

## Protocol
- 3 rounds x 8 agents (both tasks x 4 arms), arms of a round run concurrently.
- Every GPU/drive command goes through a per-agent `gpurun` (flock); lock waits and run times logged to
  ~/e39/locklog.tsv, so end-to-end time can be reported raw and minus lock waits.
- `bench DIR N`: N cold-cache runs under the lock, median time_s and all_ok; the official measure for agents and me.
- Budget ~30 min or 80 commands; stop earlier when remaining gain is small (early finish counts in favour).
- Deliverable: runs/<ID>/final/ (self-contained run.sh) + CHANGES.md; log.md per command.

## Outcome measures (decided now)
1. Final speedup: my own bench of each final/ after all rounds, 5 cold runs, interleaved, contract checked by reading
   the diff (timed region, data source, check intact). A contract breach scores as baseline.
2. Time to result: agent wall time (from the Agent tool), minus its lock waits; time to first variant within 10% of
   its final result (from log.md / locklog).
3. Targeting: share of measured variants that address a cause shown in the agent's own tool output before trying it,
   and number of variants that did not help.
4. Cost: tool calls and tokens (Agent tool usage).
5. Tool usefulness: agents' 1-5 ratings and what each tool told them.
Comparison: per task, arm medians over 3 reps; M vs NG first. A difference smaller than rep-to-rep spread is called
no difference.

## Amendment during round 1 (00:35 UTC, before any agent reported)
Eight agents on one GPU made lock waits ~70% of each agent's first ten minutes (300-460 s waited vs 30-145 s run).
All eight were told the same thing: lock waits do not count toward the 30-minute budget (they are logged and
subtracted). Rounds 2-3 get this in the brief from the start.

## Protocol gap found in round 1 (00:40 UTC)
Subagents share the parent session's local scratchpad; M-h5-1 reported its local copy of reader.c was overwritten by
another agent. Round-1 agents could in principle have seen each other's local files. Check: grep each round-1
transcript for reads of scratchpad files it did not write. Rounds 2-3: briefs require all files to stay on the node.

## Contract clarification for round 3 and scoring rule for all rounds (01:08 UTC)
Rounds 1-2 agents moved different setup ahead of the timer (pinned/staging buffers, registration, chunk index reads,
pre-forked workers). Scoring rule for every round: before the timer only imports, the output GPU allocation, and for
h5 the file/dataset open including cuFile driver and handle open (the original does that in H5Fopen). Round-1/2 finals
that do more are re-timed with that setup moved inside the timer (my edit recorded per agent), next to their as-delivered
time. Round-3 briefs state the rule explicitly (same text for every arm).

## E39b: rerun after extending GDSight's capture surface (02:10 UTC, user's direction)
E39a agents repeatedly hit one gap: Python os.preadv (glibc preadv/preadv2) reads were visible to GDSight only as
sys_io preadv2 events without offset or file, so op_table and GIOmeter could not attribute them; and sys_io keyed its
fd->file map by thread, so worker-thread reads lost their file. Changes (datacrumbs ab40389, GDSight 49446e5,
GIOmeter 6f35a2f on branch gdsight-vector-io; regression 35/35):
- libc uprobes libc_preadv, libc_preadv2, libc_pwritev, libc_pwritev2 (offset, size summed from the iovec, buffer),
  fread, fwrite (size, no offset); sys_io fd map keyed by TGID.
- op_table: libc_preadv* are POSIX operations. GIOmeter: libc_* vector calls are operations; processes with only
  POSIX data I/O are analysed. Other GIOmeter issues seen in E39a (no copy-tail rule, diff process choice, metadata
  reads in small_cufile_calls) are left unchanged so E39b differs from E39a only in capture and its consumption.
- Rounds 4-6 = E39b reps 1-3, all with round 3's briefs (explicit timed-region rule). Old prefix kept as
  ~/dc-prefix-wheelcudartdmaiter-e39a, old GIOmeter as giometer-e39a, old op_table as ~/e39/op_table_before_e39b.py.
