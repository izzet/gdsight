// SPDX-License-Identifier: MIT
/* gdsight_cudamem: CUDA memory copies (tracer/probes/cudamem.yaml).
 *
 * Libraries that stage GPU I/O through host memory move the data with cudaMemcpy* or cuMemcpy*,
 * outside cuFile, so neither attribution basis sees that cost (the HDF5 GDS VFD copies a cached
 * chunk into GPU memory row by row). Each copy is one record. A copy made through a dynamically
 * linked runtime shows at both the runtime and the driver level; the analysis drops the driver
 * record nested in a runtime copy.
 *
 * As in gdsight_cufile, an entry program saves the call's arguments and gds_cudamem_exit, attached
 * to the same function, writes the record. */
#include "cudamem.bpf.h"

#include <datacrumbs/server/bpf/common.h>

#if defined(DATACRUMBS_ENABLE) && (DATACRUMBS_ENABLE == 1)

#define GDS_ARRAY_MAX 64 /* sizes read per cuMemcpyBatchAsync */

/* A copy in progress, from entry to return, keyed by (thread, event id). */
struct gds_copy_t {
  u64 ts;
  u64 size;
  u64 kind;
  u64 count;
  u64 buf;
};
DATACRUMBS_MAP(gds_cudamem_calls, struct fn_key_t, struct gds_copy_t);

static inline __attribute__((always_inline)) int gds_copy_begin(u64 event_id, u64 size, u64 kind,
                                                                u64 count, u64 buf) {
  if (event_id == 0) return 0; /* attached without a known cookie */
  struct fn_key_t key = {};
  key.event_id = event_id;
  u64 start_ts;
  if (!need_tracing(&key, &start_ts)) return 0;
  struct gds_copy_t copy = {};
  copy.ts = bpf_ktime_get_ns();
  copy.size = size;
  copy.kind = kind;
  copy.count = count;
  copy.buf = buf;
  bpf_map_update_elem(&gds_cudamem_calls, &key, &copy, BPF_ANY);
  return 0;
}

/* Write the record of a copy when it returns. */
SEC("uretprobe")
int BPF_URETPROBE(gds_cudamem_exit) {
  u64 event_id = datacrumbs_cookie_event_id(ctx);
  if (event_id == 0) return 0;
  u64 te = bpf_ktime_get_ns();
  struct fn_key_t key = {};
  key.event_id = event_id;
  u64 start_ts;
  if (!need_tracing(&key, &start_ts)) return 0;
  struct gds_copy_t* fn = bpf_map_lookup_elem(&gds_cudamem_calls, &key);
  if (fn == 0) return 0; /* entry missed */
  if (te - fn->ts < DATACRUMBS_SKIP_SMALL_EVENTS_THRESHOLD_NS) {
    bpf_map_delete_elem(&gds_cudamem_calls, &key);
    return 0;
  }
  struct gdsight_cudamem_event_t* event;
  DATACRUMBS_RB_RESERVE(output, struct gdsight_cudamem_event_t, event);
  event->type = DATACRUMBS_PLUGIN_TYPE_GDSIGHT_CUDAMEM;
  event->id = key.id;
  event->event_id = event_id;
  DATACRUMBS_COLLECT_TIME(event);
  event->size = fn->size;
  event->kind = fn->kind;
  event->count = fn->count;
  event->buf = fn->buf;
  bpf_map_delete_elem(&gds_cudamem_calls, &key);
  DATACRUMBS_EVENT_SUBMIT(event, key.id, event_id);
  return 0;
}

/* cudaMemcpy/cudaMemcpyAsync(dst, src, count, kind[, stream]) */
SEC("uprobe")
int BPF_UPROBE(gds_cudart_copy_entry, void* dst, const void* src, u64 count, int kind) {
  return gds_copy_begin(datacrumbs_cookie_event_id(ctx), count, (u64)kind, 0, (u64)dst);
}

/* cudaMemcpy2D/cudaMemcpy2DAsync(dst, dpitch, src, spitch, width, height, kind[, stream]): height
 * is in r9 and kind is the seventh argument, on the stack above the return address. */
SEC("uprobe")
int BPF_UPROBE(gds_cudart_copy2d_entry, void* dst, u64 dpitch, const void* src, u64 spitch,
               u64 width) {
  u64 height = ctx->r9;
  int kind = 0;
  bpf_probe_read_user(&kind, sizeof(kind), (void*)(ctx->sp + 8));
  return gds_copy_begin(datacrumbs_cookie_event_id(ctx), width * height, (u64)kind, height,
                        (u64)dst);
}

/* Driver API copies (dst, src, bytes, ...). The direction comes from the function, so there is one
 * entry program per direction:
 *   gds_cu_copy_entry       cuMemcpy, cuMemcpyAsync, cuMemcpyAsync_ptsz (4, unified)
 *   gds_cu_copy_htod_entry  cuMemcpyHtoD_v2, cuMemcpyHtoDAsync_v2, cuMemcpyHtoDAsync_v2_ptsz (1)
 *   gds_cu_copy_dtoh_entry  cuMemcpyDtoH_v2, cuMemcpyDtoHAsync_v2 (2)
 *   gds_cu_copy_dtod_entry  cuMemcpyDtoD_v2, cuMemcpyDtoDAsync_v2 (3) */
#define GDS_CU_COPY_ENTRY(name, kind)                                              \
  SEC("uprobe")                                                                    \
  int BPF_UPROBE(name, u64 dst, u64 src, u64 bytes) {                              \
    return gds_copy_begin(datacrumbs_cookie_event_id(ctx), bytes, (kind), 0, dst); \
  }
GDS_CU_COPY_ENTRY(gds_cu_copy_entry, 4)
GDS_CU_COPY_ENTRY(gds_cu_copy_htod_entry, 1)
GDS_CU_COPY_ENTRY(gds_cu_copy_dtoh_entry, 2)
GDS_CU_COPY_ENTRY(gds_cu_copy_dtod_entry, 3)

/* cuMemcpyBatchAsync and cuMemcpyBatchAsync_v2(dsts, srcs, sizes, count, ...): one call carries
 * count copies (KvikIO moves its small POSIX reads to the GPU this way). size = sum of sizes[]
 * (first GDS_ARRAY_MAX), buf = dsts[0], kind unknown (4). */
SEC("uprobe")
int BPF_UPROBE(gds_cu_copy_batch_entry, const u64* dsts, const u64* srcs, const u64* sizes,
               u64 count) {
  u64 d0 = 0;
  if (dsts) bpf_probe_read_user(&d0, sizeof(d0), dsts);
  u64 total = 0;
  for (int i = 0; i < GDS_ARRAY_MAX; i++) {
    if ((u64)i >= count) break;
    u64 v = 0;
    if (bpf_probe_read_user(&v, sizeof(v), (const char*)sizes + i * sizeof(v)) != 0) break;
    total += v;
  }
  return gds_copy_begin(datacrumbs_cookie_event_id(ctx), total, 4, 0, d0);
}

#endif  // DATACRUMBS_ENABLE
