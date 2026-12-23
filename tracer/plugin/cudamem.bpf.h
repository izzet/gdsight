// SPDX-License-Identifier: MIT
#ifndef GDSIGHT_TRACER_PLUGIN_CUDAMEM_BPF_H
#define GDSIGHT_TRACER_PLUGIN_CUDAMEM_BPF_H

/* One CUDA memory copy, entry to return. Shared by the BPF programs and the decoder. Starts with
 * the datacrumbs_event_header_t fields. */
struct gdsight_cudamem_event_t {
  unsigned int type;
  unsigned long long id;
  unsigned long long event_id;
  unsigned long long ts;
  unsigned long long dur;
  unsigned long long size;  /* bytes */
  unsigned long long kind;  /* cudaMemcpyKind: 0 H2H, 1 H2D, 2 D2H, 3 D2D, 4 default or unknown */
  unsigned long long count; /* rows of a 2-D copy; 0 otherwise */
  unsigned long long buf;   /* destination */
};

#endif  // GDSIGHT_TRACER_PLUGIN_CUDAMEM_BPF_H
