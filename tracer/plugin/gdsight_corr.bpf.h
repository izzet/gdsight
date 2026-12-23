// SPDX-License-Identifier: MIT
#ifndef GDSIGHT_TRACER_PLUGIN_GDSIGHT_CORR_BPF_H
#define GDSIGHT_TRACER_PLUGIN_GDSIGHT_CORR_BPF_H

/* Cross-layer correlation ids, shared by the gdsight_cufile, gdsight_nvme and
 * gdsight_transport plugins.
 *
 * Each cuFile call gets a corr_id, its entry timestamp. Device-layer events (NVMe commands, nvidia-fs
 * and P2PDMA markers) carry the corr_id of the cuFile call they belong to, so the analysis
 * attributes them by id instead of by time containment, which breaks when cuFile overlaps async
 * calls or issues I/O from worker threads. There are two paths:
 *   - same thread (synchronous cuFile: gdsio, KvikIO): gdsight_active_op[tid] gives the id exactly.
 *   - worker thread (cuFile's internal pool, as fastsafetensors uses): gdsight_proc[tgid] holds the
 *     count of active calls and the XOR of their ids. When exactly one call is active, the XOR is
 *     that call's id. Both fields change with atomic operations (bpf_spin_lock is rejected in
 *     tracing programs). A torn read (new count, old XOR) yields A^B, which matches no cuFile call,
 *     so it gives no attribution rather than a wrong one.
 *
 * The cuFile plugin defines the maps (include with GDSIGHT_CORR_OWNER); the others declare them
 * extern. All plugin objects are linked into one datacrumbs.bpf.o, where the externs resolve.
 * Include <datacrumbs/server/bpf/common.h> first. */

struct gdsight_proc_t {
  u64 cnt;  /* cuFile calls active in this process */
  u64 xorv; /* XOR of their corr_ids: the only id when cnt == 1 */
};

#ifdef GDSIGHT_CORR_OWNER
DATACRUMBS_MAP(gdsight_active_op, u32, u64, 10240);                  /* tid -> active corr_id */
DATACRUMBS_MAP(gdsight_proc, u32, struct gdsight_proc_t, 10240);     /* tgid -> {cnt, xorv} */
#else
DATACRUMBS_MAP_EXTERN(gdsight_active_op, u32, u64, 10240);
DATACRUMBS_MAP_EXTERN(gdsight_proc, u32, struct gdsight_proc_t, 10240);
#endif

/* cuFile call entry: make corr_id this thread's active call and add it to the process. */
static inline __attribute__((always_inline, unused)) void gdsight_corr_begin(u64 corr_id) {
  u64 pt = bpf_get_current_pid_tgid();
  u32 tid = (u32)pt, tgid = (u32)(pt >> 32);
  bpf_map_update_elem(&gdsight_active_op, &tid, &corr_id, BPF_ANY);
  struct gdsight_proc_t init = {};
  bpf_map_update_elem(&gdsight_proc, &tgid, &init, BPF_NOEXIST);
  struct gdsight_proc_t* p = bpf_map_lookup_elem(&gdsight_proc, &tgid);
  if (p) {
    __sync_fetch_and_add(&p->cnt, 1);
    __sync_fetch_and_xor(&p->xorv, corr_id);
  }
}

/* cuFile call exit: remove this thread's active call from the process. */
static inline __attribute__((always_inline, unused)) void gdsight_corr_end(void) {
  u64 pt = bpf_get_current_pid_tgid();
  u32 tid = (u32)pt, tgid = (u32)(pt >> 32);
  u64* mine = bpf_map_lookup_elem(&gdsight_active_op, &tid);
  struct gdsight_proc_t* p = bpf_map_lookup_elem(&gdsight_proc, &tgid);
  if (p && mine) {
    __sync_fetch_and_xor(&p->xorv, *mine);
    __sync_fetch_and_add(&p->cnt, (u64)-1);
  }
  bpf_map_delete_elem(&gdsight_active_op, &tid);
}

/* Device layer: the corr_id of the cuFile call this event belongs to, or 0. *sync_out is 1 when
 * the id came from the same thread: a synchronous call holds its thread, so nothing else can fire
 * there while it is active, and the owner is certain. The worker-thread fallback sets it to 0; the
 * analysis never uses such an id to break an address tie. */
static inline __attribute__((always_inline, unused)) u64 gdsight_corr_current(u32* sync_out) {
  u64 pt = bpf_get_current_pid_tgid();
  u32 tid = (u32)pt, tgid = (u32)(pt >> 32);
  if (sync_out) *sync_out = 0;
  u64* c = bpf_map_lookup_elem(&gdsight_active_op, &tid);
  if (c) {
    if (sync_out) *sync_out = 1;
    return *c;
  }
  struct gdsight_proc_t* p = bpf_map_lookup_elem(&gdsight_proc, &tgid);
  if (p) {
    u64 cnt = p->cnt, xorv = p->xorv;
    if (cnt == 1) return xorv;
  }
  return 0;
}

#endif  // GDSIGHT_TRACER_PLUGIN_GDSIGHT_CORR_BPF_H
