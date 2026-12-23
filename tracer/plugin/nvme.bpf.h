// SPDX-License-Identifier: MIT
#ifndef GDSIGHT_TRACER_PLUGIN_NVME_BPF_H
#define GDSIGHT_TRACER_PLUGIN_NVME_BPF_H

/* One NVMe command: an issue record (dur 0) when nvme_setup_cmd builds it, and a completion record
 * (ts = issue time, dur = latency) when it completes. Starts with the datacrumbs_event_header_t
 * fields. */
struct gdsight_nvme_event_t {
  unsigned int type;
  unsigned long long id;
  unsigned long long event_id;
  unsigned long long ts;
  unsigned long long dur;
  unsigned long long size;    /* bytes */
  unsigned long long sector;  /* first 512-byte sector */
  unsigned long long corr_id; /* the cuFile call the command belongs to; 0 if none or completion */
  unsigned long long sync;    /* 1: corr_id came from the same thread, so the owner is certain */
  unsigned long long op;      /* req->cmd_flags & REQ_OP_MASK: 0 read, 1 write */
};

#endif  // GDSIGHT_TRACER_PLUGIN_NVME_BPF_H
