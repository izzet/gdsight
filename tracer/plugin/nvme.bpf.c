// SPDX-License-Identifier: MIT
/* gdsight_nvme: NVMe commands, as the device sees them (tracer/probes/nvme.yaml).
 *
 * gds_nvme_setup_cmd attaches to nvme_setup_cmd and writes an issue record with the command's size,
 * sector, direction and the corr_id of the cuFile call it belongs to. nvme_setup_cmd runs in the
 * submitting process, also for GDS reads from cuFile's worker threads, so need_tracing applies.
 *
 * A completion runs in interrupt context, outside the traced process, so need_tracing cannot filter
 * it. The issue program keeps each traced command's request pointer with its issue time; the
 * completion program, attached to nvme_complete_rq and nvme_complete_batch_req, looks it up,
 * writes one interval record (ts = issue, dur = latency) and drops the entry. */
#include "nvme.bpf.h"

#include <datacrumbs/server/bpf/common.h>

#include "gdsight_corr.bpf.h"

#if defined(DATACRUMBS_ENABLE) && (DATACRUMBS_ENABLE == 1)

struct gds_nvme_inflight_t {
  u64 ts;
  u64 id;
  u64 size;
  u64 sector;
  u64 op;
};
DATACRUMBS_MAP(gds_nvme_inflight, u64, struct gds_nvme_inflight_t);

/* req->cmd_flags low bits hold the operation (REQ_OP_READ 0, REQ_OP_WRITE 1; REQ_OP_BITS is 8).
 * Defined here because vmlinux BTF carries the field but not the kernel's REQ_OP_* macros. */
#define GDS_REQ_OP_MASK ((u64)((1 << 8) - 1))

/* nvme_setup_cmd(struct nvme_ns* ns, struct request* req) */
SEC("kprobe")
int BPF_KPROBE(gds_nvme_setup_cmd, void* ns, struct request* req) {
  u64 event_id = datacrumbs_cookie_event_id(ctx);
  if (event_id == 0) return 0;
  struct fn_key_t key = {};
  key.event_id = event_id;
  u64 start_ts;
  if (!need_tracing(&key, &start_ts)) return 0;
  u64 size = BPF_CORE_READ(req, __data_len);
  u64 sector = BPF_CORE_READ(req, __sector);
  u32 cf = 0;
  bpf_core_read(&cf, sizeof(cf), &req->cmd_flags);
  u64 op = (u64)cf & GDS_REQ_OP_MASK;
  u64 ts = bpf_ktime_get_ns(); /* one clock read: issue record and completion share it */

  struct gds_nvme_inflight_t v = {.ts = ts, .id = key.id, .size = size, .sector = sector, .op = op};
  u64 req_key = (u64)req;
  bpf_map_update_elem(&gds_nvme_inflight, &req_key, &v, BPF_ANY);

  struct gdsight_nvme_event_t* event;
  DATACRUMBS_RB_RESERVE(output, struct gdsight_nvme_event_t, event);
  event->type = DATACRUMBS_PLUGIN_TYPE_GDSIGHT_NVME;
  event->id = key.id;
  event->event_id = event_id;
  event->ts = ts;
  event->dur = 0;
  event->size = size;
  event->sector = sector;
  event->op = op; /* RMW under a write workload shows as read commands */
  u32 sync = 0;
  event->corr_id = gdsight_corr_current(&sync);
  event->sync = sync;
  DATACRUMBS_EVENT_SUBMIT(event, key.id, event_id);
  return 0;
}

/* nvme_complete_rq(struct request* req), nvme_complete_batch_req(struct request* req) */
SEC("kprobe")
int BPF_KPROBE(gds_nvme_complete, struct request* req) {
  u64 event_id = datacrumbs_cookie_event_id(ctx);
  if (event_id == 0) return 0;
  u64 req_key = (u64)req;
  struct gds_nvme_inflight_t* v = bpf_map_lookup_elem(&gds_nvme_inflight, &req_key);
  if (v == 0) return 0; /* not a traced command */
  u64 te = bpf_ktime_get_ns();
  u64 id = v->id;
  struct gdsight_nvme_event_t* event;
  DATACRUMBS_RB_RESERVE(output, struct gdsight_nvme_event_t, event);
  event->type = DATACRUMBS_PLUGIN_TYPE_GDSIGHT_NVME;
  event->id = id;
  event->event_id = event_id;
  event->ts = v->ts;
  event->dur = te - v->ts;
  event->size = v->size;
  event->sector = v->sector;
  event->op = v->op;
  event->corr_id = 0;
  event->sync = 0;
  bpf_map_delete_elem(&gds_nvme_inflight, &req_key);
  DATACRUMBS_EVENT_SUBMIT(event, id, event_id);
  return 0;
}

#endif  // DATACRUMBS_ENABLE
