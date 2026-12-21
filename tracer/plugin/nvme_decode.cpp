// SPDX-License-Identifier: MIT
// Trace args of gdsight_nvme records: size, sector and op always; corr_id and sync when the
// command belongs to a cuFile call.
#include <datacrumbs/server/process/plugin_decoder.h>

#include "nvme.bpf.h"

namespace {

datacrumbs::EventWithId* decode_nvme_event(const void* data, size_t size, uint64_t index) {
  if (size < sizeof(gdsight_nvme_event_t)) {
    return nullptr;
  }
  const auto* event = static_cast<const gdsight_nvme_event_t*>(data);
  auto* args = new DataCrumbsArgs();
  args->emplace("size", event->size);
  args->emplace("sector", event->sector);
  args->emplace("op", event->op);
  if (event->corr_id != 0) {
    args->emplace("corr_id", event->corr_id);
    args->emplace("sync", event->sync);
  }
  return datacrumbs::make_plugin_event(event, index, args);
}

}  // namespace

DATACRUMBS_REGISTER_DECODER(gdsight_nvme, decode_nvme_event);
