# Strict re-timing of round-1/2 finals (scoring rule in PLAN.md, 01:08 UTC)

`strict.py` copies each final whose pre-timer setup goes beyond the rule into ~/e39/strict/<id>/, times each
disallowed setup block and adds that time to the reported time. The CUDA context is created first (cudaFree(0)) so it
is never charged. Over-charge noted: N-h5-1's and NG-h5-2's wrapped blocks also contain the output cudaMalloc (a few ms
at most). Agents' own files are untouched.

| id | disallowed setup before the timer | as delivered (agent bench) | strict, first check run |
|---|---|---|---|
| N-h5-1 | mmap + 8 forked workers (each opens the file), staging cudaMalloc, cudaHostRegister of 256 MiB | 0.0956 | 0.2529 |
| NG-h5-1 | staging cudaMalloc, cuFileBufRegister (68 ms) | 0.0889 | 0.1574 |
| NG-h5-2 | staging cudaMalloc, H5Dchunk_iter, offset tables, cuFileBufRegister, pthread_create | 0.0874 | 0.1605 |
| M-h5-1 | staging cudaMalloc, stream create | 0.0975 | 0.0964 |
| N-h5-2 | staging cudaMalloc | 0.0970 | 0.0958 |
| M-kv-2 | pinned ring and host buffers, 32 streams | 0.0819 | 0.1371 |
Not affected (only allowed setup before the timer): all other kv finals, G-h5-1, G-h5-2, M-h5-2.
Final numbers come from the interleaved 5-run evaluation after round 3.
The round-1/2 briefs did not state this rule (they barred loading data ahead, not pinning or registering buffers), so
both columns are reported; round-3 briefs state it.
