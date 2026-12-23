// SPDX-License-Identifier: MIT
// Trace args of gdsight_cufile records. Fields that are zero are left out, as GDSight traces have
// always done; a batch entry always carries its index and cookie, and a completion its cookie,
// since 0 is a legal cookie. "dev" is written as stat(2) gives st_dev, so it compares with the
// st_dev of the file on the traced machine.
#include <sys/sysmacros.h>

#include <datacrumbs/server/process/plugin_decoder.h>

#include "cufile.bpf.h"

namespace {

// The kernel's dev_t (MAJOR = dev >> 20, MINOR = the low 20 bits) as user space encodes it.
unsigned long long user_dev(unsigned long long kernel_dev) {
  return makedev(static_cast<unsigned int>(kernel_dev >> 20),
                 static_cast<unsigned int>(kernel_dev & ((1ULL << 20) - 1)));
}

datacrumbs::EventWithId* decode_cufile_event(const void* data, size_t size, uint64_t index) {
  if (size < sizeof(gdsight_cufile_event_t)) {
    return nullptr;
  }
  const auto* event = static_cast<const gdsight_cufile_event_t*>(data);
  auto* args = new DataCrumbsArgs();
  switch (event->kind) {
    case GDSIGHT_CUFILE_BATCH_ENTRY:
      args->emplace("entry", static_cast<unsigned long long>(event->entry));
      if (event->size != 0) {
        args->emplace("size", event->size);
        args->emplace("offset", event->offset);
      }
      args->emplace("cookie", event->cookie);  // 0 is a legal cookie: always written
      if (event->corr_id != 0) args->emplace("corr_id", event->corr_id);
      if (event->fh != 0) args->emplace("fh", event->fh);
      break;
    case GDSIGHT_CUFILE_BATCH_DONE:
      args->emplace("cookie", event->cookie);
      break;
    default:  // GDSIGHT_CUFILE_CALL
      if (event->size != 0) {
        args->emplace("size", event->size);
        args->emplace("offset", event->offset);
      }
      if (event->count != 0) args->emplace("count", event->count);
      if (event->buf != 0) args->emplace("buf", event->buf);
      if (event->corr_id != 0) args->emplace("corr_id", event->corr_id);
      if (event->fh != 0) args->emplace("fh", event->fh);
      if (event->ino != 0) {  // cuFileHandleRegister of a descriptor
        args->emplace("dev", user_dev(event->dev));
        args->emplace("ino", event->ino);
      }
      break;
  }
  return datacrumbs::make_plugin_event(event, index, args);
}

}  // namespace

DATACRUMBS_REGISTER_DECODER(gdsight_cufile, decode_cufile_event);
