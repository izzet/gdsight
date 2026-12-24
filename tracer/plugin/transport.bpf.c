// SPDX-License-Identifier: MIT
/* gdsight_transport: kernel functions that show which GDS transport moved the data.
 *
 * One kprobe program, attached where a custom probe says:
 *   nvidia-fs (tracer/probes/nvidiafs.yaml)
 *     nvfs_io_start_op              one per cuFile I/O entering the nvidia-fs driver
 *     nvfs_get_p2p_dma_mapping      the zero-copy P2P DMA path was taken
 *     nvfs_mgroup_pin_shadow_pages  a GPU buffer was mapped: once per registration, or inside the
 *                                   cuFile call when the buffer is not registered (setup, not a
 *                                   sign of host staging)
 *   kernel PCI P2PDMA (tracer/probes/p2pdma.yaml), which bypasses nvidia-fs
 *     pci_p2pdma_map_segment        kernels 6.0 to 6.15: one per scatter-gather segment mapped to
 *                                   GPU BAR memory
 *     __pci_p2pdma_update_state     kernels 6.16 and later: one per request with P2P pages
 *                                   (host-staged reads fire neither)
 * Each record carries the corr_id of the cuFile call on this thread, so the analysis attributes
 * it by id. */
#include "transport.bpf.h"

#include <datacrumbs/server/bpf/common.h>

#include "gdsight_corr.bpf.h"

#if defined(DATACRUMBS_ENABLE) && (DATACRUMBS_ENABLE == 1)

SEC("kprobe")
int BPF_KPROBE(gds_transport) {
  u64 event_id = datacrumbs_cookie_event_id(ctx);
  if (event_id == 0) return 0;
  u64 ts = bpf_ktime_get_ns();
  struct fn_key_t key = {};
  key.event_id = event_id;
  u64 start_ts;
  if (!need_tracing(&key, &start_ts)) return 0;
  struct gdsight_transport_event_t* event;
  DATACRUMBS_RB_RESERVE(output, struct gdsight_transport_event_t, event);
  event->type = DATACRUMBS_PLUGIN_TYPE_GDSIGHT_TRANSPORT;
  event->id = key.id;
  event->event_id = event_id;
  event->ts = ts;
  event->dur = 0;
  event->corr_id = gdsight_corr_current(0);
  DATACRUMBS_EVENT_SUBMIT(event, key.id, event_id);
  return 0;
}

#endif  // DATACRUMBS_ENABLE
