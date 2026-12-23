// SPDX-License-Identifier: MIT
// Trace args of gdsight_cudamem records. The copy's kind is written as "offset", as GDSight traces
// have always done; count and buf are left out when zero.
#include <datacrumbs/server/process/plugin_decoder.h>

#include "cudamem.bpf.h"

namespace {

datacrumbs::EventWithId* decode_cudamem_event(const void* data, size_t size, uint64_t index) {
  if (size < sizeof(gdsight_cudamem_event_t)) {
    return nullptr;
  }
  const auto* event = static_cast<const gdsight_cudamem_event_t*>(data);
  auto* args = new DataCrumbsArgs();
  if (event->size != 0) {
    args->emplace("size", event->size);
    args->emplace("offset", event->kind);
  }
  if (event->count != 0) args->emplace("count", event->count);
  if (event->buf != 0) args->emplace("buf", event->buf);
  return datacrumbs::make_plugin_event(event, index, args);
}

}  // namespace

DATACRUMBS_REGISTER_DECODER(gdsight_cudamem, decode_cudamem_event);
