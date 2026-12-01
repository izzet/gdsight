# E39 round 1, as reported by the agents (their own final bench; my re-measurement comes later)

| id | final median | speedup | wall | tool calls | tokens | main change | path to it |
|---|---|---|---|---|---|---|---|
| N-kv-1 | 0.0931 s | 9.5x | 20.5 min | 33 | 120k | drop cuFile; O_DIRECT C helper, 32 threads | nsys cuda_api_sum: 0.73 s cuFile/KvikIO start-up inside the timer |
| G-kv-1 | 0.0818 s | 10.8x | 23.7 min | 36 | 120k | drop cuFile; Python O_DIRECT, 4 shard + 32 row threads | GDSight: cuFileHandleRegister 682 ms; NVMe timeline for the thread split. Read ~45 lines of another agent's loader in the shared scratchpad (says nothing adopted) |
| NG-kv-1 | 0.0929 s | 9.5x | 22.2 min | 36 | 126k | drop cuFile; pinned 1 MiB slots, 20-row batches | nsys start-up cost; GDSight NVMe timeline for batching; op_table empty on preadv2 |
| M-kv-1 | 0.0861 s | 10.2x | 21.4 min | 28 | 119k | drop cuFile; pageable, 2 block + 12 row threads | giometer setup_cost 0.783 s + ceiling; device_bound led to the thread split; nsys showed cudaHostAlloc 158 ms |
| N-h5-1 | 0.0956 s | 39x | 20.1 min | 30 | 117k | chunk reads to pinned host + GPU kernel, 8 forked workers | nsys cuda_api_sum: 262k x 1 KiB cudaMemcpy; dd for the ceiling |
| G-h5-1 | 0.0909 s | 41x | 16.2 min | 36 | 116k | chunk_iter + cuFile span reads + 2-D copies, unregistered, overlap | GDSight raw cudaMemcpy count; registration 69 ms from trace |
| NG-h5-1 | 0.0889 s | 42x | 16.0 min | 20 | 108k | same design, registered, overlap | GDSight op_table + own count; nsys showed copies after reads |
| M-h5-1 | 0.0975 s | 38.5x | 15.9 min | 24 | 100k | same design, unregistered, no overlap | giometer small_copies 72%; stopped on NO CHANGE |
Wall = Agent duration (includes lock waits, which overlap the agents' own work).
