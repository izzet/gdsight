// SPDX-License-Identifier: MIT
#ifndef GDSIGHT_TRACER_PLUGIN_TRANSPORT_BPF_H
#define GDSIGHT_TRACER_PLUGIN_TRANSPORT_BPF_H

/* A kernel function on the GDS data path ran: a point record (dur 0) stamped with the cuFile call
 * it belongs to. Which function it was (the event name) is the signal. Starts with the
 * datacrumbs_event_header_t fields. */
struct gdsight_transport_event_t {
  unsigned int type;
  unsigned long long id;
  unsigned long long event_id;
  unsigned long long ts;
  unsigned long long dur;
  unsigned long long corr_id; /* the cuFile call this belongs to, or 0 */
};

#endif  // GDSIGHT_TRACER_PLUGIN_TRANSPORT_BPF_H
