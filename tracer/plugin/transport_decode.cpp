// SPDX-License-Identifier: MIT
// Trace args of gdsight_transport records: corr_id, when the marker belongs to a cuFile call.
#include <datacrumbs/server/process/plugin_decoder.h>

#include "transport.bpf.h"

namespace {

datacrumbs::EventWithId* decode_transport_event(const void* data, size_t size, uint64_t index) {
  if (size < sizeof(gdsight_transport_event_t)) {
    return nullptr;
  }
  const auto* event = static_cast<const gdsight_transport_event_t*>(data);
  auto* args = new DataCrumbsArgs();
  if (event->corr_id != 0) {
    args->emplace("corr_id", event->corr_id);
  }
  return datacrumbs::make_plugin_event(event, index, args);
}

}  // namespace

DATACRUMBS_REGISTER_DECODER(gdsight_transport, decode_transport_event);
