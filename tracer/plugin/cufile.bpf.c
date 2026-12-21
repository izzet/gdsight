// SPDX-License-Identifier: MIT
/* gdsight_cufile: cuFile calls, and the CUDA copies that move data a library staged in host memory.
 *
 * Programs have bare uprobe/uretprobe sections. A custom probe names the functions and the library
 * (tracer/probes/cufile.yaml, cuda-copies.yaml), and datacrumbs attaches each program there with
 * an attach cookie that carries the function's event id. One program can serve several functions
 * of the same signature; the cookie tells them apart. An entry program saves the call's arguments,
 * and gds_cufile_exit or gds_plain_exit, attached to the same function, writes the record. */
#include "cufile.bpf.h"

#include <datacrumbs/server/bpf/common.h>

#define GDSIGHT_CORR_OWNER
#include "gdsight_corr.bpf.h"

#if defined(DATACRUMBS_ENABLE) && (DATACRUMBS_ENABLE == 1)

/* A call in progress, from entry to return, keyed by (thread, event id). */
struct gds_call_t {
  u64 ts;
  u64 size;
  u64 offset;
  u64 count;
  u64 buf;
  u64 fh;     /* the call's CUfileHandle_t */
  u64 fh_out; /* cuFileHandleRegister: where it writes the new handle, read on return */
  u64 dev;    /* cuFileHandleRegister: the registered file's device and inode */
  u64 ino;
};
DATACRUMBS_MAP(gds_cufile_calls, struct fn_key_t, struct gds_call_t);

/* cuFileBatchIOGetStatus fills *nr and the events array on return, so their addresses are kept
 * from entry to exit. Keyed by pid_tgid: one reap call per thread at a time. */
struct gds_reap_t {
  u64 nr_ptr;
  u64 ev_ptr;
};
DATACRUMBS_MAP(gds_cufile_reaps, u64, struct gds_reap_t);

/* CUfileIOParams_t (cufile.h): 64 bytes; file_offset at +16, size at +32 (union batch), fh at
 * +40, cookie at +56. Callers set the cookie per entry (NIXL: &params[i]). */
#define GDS_IOPARAMS_STRIDE 64
#define GDS_IOPARAMS_OFF_FILEOFFSET 16
#define GDS_IOPARAMS_OFF_SIZE 32
#define GDS_IOPARAMS_OFF_FH 40
#define GDS_IOPARAMS_OFF_COOKIE 56
/* CUfileDescr_t (cufile.h): type (CUfileFileHandleType) at +0, the union handle at +8, whose fd
 * a descriptor of type CU_FILE_HANDLE_TYPE_OPAQUE_FD (1) uses. */
#define GDS_DESCR_OFF_TYPE 0
#define GDS_DESCR_OFF_FD 8
#define GDS_HANDLE_TYPE_OPAQUE_FD 1
/* CUfileIOEvents_t (cufile.h): {void* cookie; CUfileStatus_t status; size_t ret}, 24 bytes. */
#define GDS_IOEVENTS_STRIDE 24
#define GDS_IOEVENTS_OFF_COOKIE 0
#define GDS_BATCH_MAX 256 /* entries read per batch call */
#define GDS_ARRAY_MAX 64  /* sizes read per cuMemcpyBatchAsync */

/* Record a call's start and arguments. corr: a cuFile I/O call, which device events attribute to.
 * fh, fh_out, dev, ino: see struct gds_call_t. */
static inline __attribute__((always_inline)) int gds_call_begin_file(u64 event_id, u64 size,
                                                                     u64 offset, u64 count, u64 buf,
                                                                     int corr, u64 fh, u64 fh_out,
                                                                     u64 dev, u64 ino) {
  if (event_id == 0) return 0; /* attached without a known cookie */
  struct fn_key_t key = {};
  key.event_id = event_id;
  u64 start_ts;
  if (!need_tracing(&key, &start_ts)) return 0;
  struct gds_call_t call = {};
  call.ts = bpf_ktime_get_ns();
  call.size = size;
  call.offset = offset;
  call.count = count;
  call.buf = buf;
  call.fh = fh;
  call.fh_out = fh_out;
  call.dev = dev;
  call.ino = ino;
  bpf_map_update_elem(&gds_cufile_calls, &key, &call, BPF_ANY);
  if (corr) gdsight_corr_begin(call.ts); /* corr_id = the call's entry time */
  return 0;
}

static inline __attribute__((always_inline)) int gds_call_begin(u64 event_id, u64 size, u64 offset,
                                                                u64 count, u64 buf, int corr) {
  return gds_call_begin_file(event_id, size, offset, count, buf, corr, 0, 0, 0, 0);
}

/* The device (s_dev of its file system, the kernel's dev_t) and inode of the calling process's
 * descriptor fd; left unchanged if fd is not open. */
static inline __attribute__((always_inline)) void gds_fd_file(int fd, u64* dev, u64* ino) {
  struct task_struct* task = (struct task_struct*)bpf_get_current_task();
  struct fdtable* fdt = BPF_CORE_READ(task, files, fdt);
  if (!fdt || fd < 0 || (unsigned int)fd >= BPF_CORE_READ(fdt, max_fds)) return;
  struct file** fds = BPF_CORE_READ(fdt, fd);
  struct file* f = 0;
  bpf_probe_read_kernel(&f, sizeof(f), fds + fd);
  if (!f) return;
  struct inode* inode = BPF_CORE_READ(f, f_inode);
  if (!inode) return;
  *ino = BPF_CORE_READ(inode, i_ino);
  *dev = BPF_CORE_READ(inode, i_sb, s_dev);
}

/* Write the record of a call when it returns. */
static inline __attribute__((always_inline)) int gds_call_end(u64 event_id, int corr) {
  if (event_id == 0) return 0;
  u64 te = bpf_ktime_get_ns();
  struct fn_key_t key = {};
  key.event_id = event_id;
  u64 start_ts;
  if (!need_tracing(&key, &start_ts)) return 0;
  struct gds_call_t* fn = bpf_map_lookup_elem(&gds_cufile_calls, &key);
  if (fn == 0) return 0; /* entry missed */
  u64 corr_id = 0;
  if (corr) {
    corr_id = fn->ts;
    gdsight_corr_end(); /* the call is over: stop attributing device events to it */
  }
  u64 fh = fn->fh;
  if (fn->fh_out) bpf_probe_read_user(&fh, sizeof(fh), (void*)fn->fh_out);
  if (te - fn->ts < DATACRUMBS_SKIP_SMALL_EVENTS_THRESHOLD_NS) {
    bpf_map_delete_elem(&gds_cufile_calls, &key);
    return 0;
  }
  struct gdsight_cufile_event_t* event;
  DATACRUMBS_RB_RESERVE(output, struct gdsight_cufile_event_t, event);
  event->type = DATACRUMBS_PLUGIN_TYPE_GDSIGHT_CUFILE;
  event->id = key.id;
  event->event_id = event_id;
  DATACRUMBS_COLLECT_TIME(event);
  event->size = fn->size;
  event->offset = fn->offset;
  event->count = fn->count;
  event->corr_id = corr_id;
  event->buf = fn->buf;
  event->cookie = 0;
  event->kind = GDSIGHT_CUFILE_CALL;
  event->entry = 0;
  event->fh = fh;
  event->dev = fn->dev;
  event->ino = fn->ino;
  bpf_map_delete_elem(&gds_cufile_calls, &key);
  DATACRUMBS_EVENT_SUBMIT(event, key.id, event_id);
  return 0;
}

/* ---- cuFile I/O calls: they register a corr_id ---- */

/* cuFileRead/cuFileWrite(fh, bufPtr_base, size, file_offset, bufPtr_offset): the data lands at
 * bufPtr_base + bufPtr_offset. */
SEC("uprobe")
int BPF_UPROBE(gds_cufile_rw_entry, void* fh, void* buf, u64 size, u64 file_offset, u64 buf_off) {
  return gds_call_begin_file(datacrumbs_cookie_event_id(ctx), size, file_offset, 0,
                             (u64)buf + buf_off, 1, (u64)fh, 0, 0, 0);
}

/* cuFileReadAsync/cuFileWriteAsync(fh, buf, size_t* size_p, off_t* file_offset_p, ...): size and
 * offset are pointers. */
SEC("uprobe")
int BPF_UPROBE(gds_cufile_async_entry, void* fh, void* buf, u64* size_p, u64* file_offset_p) {
  u64 size = 0, off = 0;
  if (size_p) bpf_probe_read_user(&size, sizeof(size), size_p);
  if (file_offset_p) bpf_probe_read_user(&off, sizeof(off), file_offset_p);
  return gds_call_begin_file(datacrumbs_cookie_event_id(ctx), size, off, 0, (u64)buf, 1, (u64)fh,
                             0, 0, 0);
}

/* cuFileHandleRegister(CUfileHandle_t* fh, CUfileDescr_t* descr): the file behind a descriptor is
 * read from the process's file table on entry; the new handle from *fh on return. */
SEC("uprobe")
int BPF_UPROBE(gds_cufile_handle_register_entry, void* fh_out, void* descr) {
  int type = 0, fd = -1;
  u64 dev = 0, ino = 0;
  if (descr) {
    bpf_probe_read_user(&type, sizeof(type), (char*)descr + GDS_DESCR_OFF_TYPE);
    bpf_probe_read_user(&fd, sizeof(fd), (char*)descr + GDS_DESCR_OFF_FD);
  }
  if (type == GDS_HANDLE_TYPE_OPAQUE_FD) gds_fd_file(fd, &dev, &ino);
  return gds_call_begin_file(datacrumbs_cookie_event_id(ctx), 0, 0, 0, 0, 1, 0, (u64)fh_out, dev,
                             ino);
}

SEC("uretprobe")
int BPF_URETPROBE(gds_cufile_exit) { return gds_call_end(datacrumbs_cookie_event_id(ctx), 1); }

/* ---- cuFileBatchIOSubmit(batch, nr, CUfileIOParams_t* iocbp, flags) ----
 * The call is one record with the summed size, the first entry's offset and nr as count. The
 * address basis needs each entry's range, so the entry program also writes one batch-entry record
 * per iocbp[i], with its offset, size and cookie and the submit's corr_id. */
struct gds_batch_sum_t {
  void* iocbp;
  u64 total;
  u64 off0;
};
static long gds_batch_sum_cb(u32 i, void* data) {
  struct gds_batch_sum_t* s = data;
  u64 sz = 0;
  char* p = (char*)s->iocbp + (u64)i * GDS_IOPARAMS_STRIDE;
  bpf_probe_read_user(&sz, sizeof(sz), p + GDS_IOPARAMS_OFF_SIZE);
  s->total += sz;
  if (i == 0) bpf_probe_read_user(&s->off0, sizeof(s->off0), p + GDS_IOPARAMS_OFF_FILEOFFSET);
  return 0;
}

struct gds_batch_emit_t {
  void* iocbp;
  u64 corr;
  u64 id;
  u64 event_id;
};
static long gds_batch_emit_cb(u32 i, void* data) {
  struct gds_batch_emit_t* c = data;
  u64 event_id = c->event_id;
  u64 sz = 0, off = 0, ck = 0, fh = 0;
  char* p = (char*)c->iocbp + (u64)i * GDS_IOPARAMS_STRIDE;
  bpf_probe_read_user(&sz, sizeof(sz), p + GDS_IOPARAMS_OFF_SIZE);
  bpf_probe_read_user(&off, sizeof(off), p + GDS_IOPARAMS_OFF_FILEOFFSET);
  bpf_probe_read_user(&ck, sizeof(ck), p + GDS_IOPARAMS_OFF_COOKIE);
  bpf_probe_read_user(&fh, sizeof(fh), p + GDS_IOPARAMS_OFF_FH);
  struct gdsight_cufile_event_t* event;
  DATACRUMBS_RB_RESERVE(output, struct gdsight_cufile_event_t, event);
  event->type = DATACRUMBS_PLUGIN_TYPE_GDSIGHT_CUFILE;
  event->id = c->id;
  event->event_id = event_id;
  event->ts = c->corr;
  event->dur = 0;
  event->size = sz;
  event->offset = off;
  event->count = 0;
  event->corr_id = c->corr;
  event->buf = 0;
  event->cookie = ck;
  event->kind = GDSIGHT_CUFILE_BATCH_ENTRY;
  event->entry = i;
  event->fh = fh;
  event->dev = 0;
  event->ino = 0;
  DATACRUMBS_EVENT_SUBMIT(event, c->id, event_id);
  return 0;
}

SEC("uprobe")
int BPF_UPROBE(gds_cufile_batch_submit_entry, void* batch, unsigned int nr, void* iocbp,
               unsigned int flags) {
  u64 event_id = datacrumbs_cookie_event_id(ctx);
  if (event_id == 0) return 0;
  unsigned int n = nr;
  if (n > GDS_BATCH_MAX) n = GDS_BATCH_MAX;
  /* bpf_loop: the verifier checks the body once instead of unrolling it; kernel 7.0's verifier
   * rejected the unrolled loop as too complex. */
  struct gds_batch_sum_t s = {.iocbp = iocbp};
  bpf_loop(n, gds_batch_sum_cb, &s, 0);
  gds_call_begin(event_id, s.total, s.off0, nr, 0, 1);

  struct fn_key_t key = {};
  key.event_id = event_id;
  u64 start_ts;
  if (!need_tracing(&key, &start_ts)) return 0;
  struct gds_call_t* call = bpf_map_lookup_elem(&gds_cufile_calls, &key);
  struct gds_batch_emit_t c = {
      .iocbp = iocbp, .corr = call ? call->ts : 0, .id = key.id, .event_id = event_id};
  bpf_loop(n, gds_batch_emit_cb, &c, 0);
  return 0;
}

/* ---- cuFileBatchIOGetStatus(batch, min_nr, unsigned* nr, CUfileIOEvents_t* iocbp, timeout) ----
 * An async submit returns before its I/O runs. Each completion this call reaps carries the cookie
 * the submit set, so one batch-done record per cookie lets the analysis retire that entry from the
 * address candidates, and a later command over the same range is not ambiguous. */
SEC("uprobe")
int BPF_UPROBE(gds_cufile_status_entry, void* batch, unsigned int min_nr, void* nr_p,
               void* iocbp) {
  if (datacrumbs_cookie_event_id(ctx) == 0) return 0;
  struct fn_key_t key = {};
  u64 start_ts;
  if (!need_tracing(&key, &start_ts)) return 0;
  u64 tid = bpf_get_current_pid_tgid();
  struct gds_reap_t v = {.nr_ptr = (u64)nr_p, .ev_ptr = (u64)iocbp};
  bpf_map_update_elem(&gds_cufile_reaps, &tid, &v, BPF_ANY);
  return 0;
}

struct gds_batch_done_t {
  void* ev;
  u64 now;
  u64 id;
  u64 event_id;
};
static long gds_batch_done_cb(u32 i, void* data) {
  struct gds_batch_done_t* c = data;
  u64 event_id = c->event_id;
  u64 ck = 0;
  char* q = (char*)c->ev + (u64)i * GDS_IOEVENTS_STRIDE;
  /* A zero cookie is legal (gdsio uses slot numbers 0..3; unset cookies are all 0): record it. */
  bpf_probe_read_user(&ck, sizeof(ck), q + GDS_IOEVENTS_OFF_COOKIE);
  struct gdsight_cufile_event_t* event;
  DATACRUMBS_RB_RESERVE(output, struct gdsight_cufile_event_t, event);
  event->type = DATACRUMBS_PLUGIN_TYPE_GDSIGHT_CUFILE;
  event->id = c->id;
  event->event_id = event_id;
  event->ts = c->now;
  event->dur = 0;
  event->size = 0;
  event->offset = 0;
  event->count = 0;
  event->corr_id = 0;
  event->buf = 0;
  event->cookie = ck;
  event->kind = GDSIGHT_CUFILE_BATCH_DONE;
  event->entry = i;
  event->fh = 0;
  event->dev = 0;
  event->ino = 0;
  DATACRUMBS_EVENT_SUBMIT(event, c->id, event_id);
  return 0;
}

SEC("uretprobe")
int BPF_URETPROBE(gds_cufile_status_exit) {
  u64 event_id = datacrumbs_cookie_event_id(ctx);
  u64 tid = bpf_get_current_pid_tgid();
  struct gds_reap_t* v = bpf_map_lookup_elem(&gds_cufile_reaps, &tid);
  if (!v) return 0;
  unsigned int nr = 0;
  if (v->nr_ptr) bpf_probe_read_user(&nr, sizeof(nr), (void*)v->nr_ptr);
  void* ev = (void*)v->ev_ptr;
  bpf_map_delete_elem(&gds_cufile_reaps, &tid);
  if (event_id == 0 || !ev || !nr) return 0;
  struct fn_key_t key = {};
  u64 start_ts;
  if (!need_tracing(&key, &start_ts)) return 0;
  struct gds_batch_done_t c = {
      .ev = ev, .now = bpf_ktime_get_ns(), .id = key.id, .event_id = event_id};
  unsigned int n = nr;
  if (n > GDS_BATCH_MAX) n = GDS_BATCH_MAX;
  bpf_loop(n, gds_batch_done_cb, &c, 0);
  return 0;
}

/* ---- calls that are not file I/O: no corr_id ---- */

/* cuFileBufRegister(devPtr_base, length, flags). cuFile stages a read into an unregistered buffer
 * through its own buffers and copies it after, so the registered ranges tell a staged call from one
 * that read straight into the application's memory. */
SEC("uprobe")
int BPF_UPROBE(gds_buf_register_entry, void* dev_ptr, u64 length) {
  return gds_call_begin(datacrumbs_cookie_event_id(ctx), length, 0, 0, (u64)dev_ptr, 0);
}

/* cuFileBufDeregister(devPtr_base) */
SEC("uprobe")
int BPF_UPROBE(gds_buf_deregister_entry, void* dev_ptr) {
  return gds_call_begin(datacrumbs_cookie_event_id(ctx), 0, 0, 0, (u64)dev_ptr, 0);
}

SEC("uretprobe")
int BPF_URETPROBE(gds_plain_exit) { return gds_call_end(datacrumbs_cookie_event_id(ctx), 0); }

/* ---- CUDA copies (tracer/probes/cuda-copies.yaml) ----
 * Libraries that stage GPU I/O through host memory move the data with cudaMemcpy* or cuMemcpy*,
 * outside cuFile, so neither attribution basis sees that cost (the HDF5 GDS VFD copies a cached
 * chunk into GPU memory row by row). Each copy is one record: size = bytes, offset =
 * cudaMemcpyKind (0 H2H, 1 H2D, 2 D2H, 3 D2D, 4 default or unknown), count = rows (2-D copies),
 * buf = destination. A copy made through a dynamically linked runtime shows at both the runtime
 * and the driver level; the analysis drops the driver record nested in a runtime copy. */

/* cudaMemcpy/cudaMemcpyAsync(dst, src, count, kind[, stream]) */
SEC("uprobe")
int BPF_UPROBE(gds_cudart_copy_entry, void* dst, const void* src, u64 count, int kind) {
  return gds_call_begin(datacrumbs_cookie_event_id(ctx), count, (u64)kind, 0, (u64)dst, 0);
}

/* cudaMemcpy2D/cudaMemcpy2DAsync(dst, dpitch, src, spitch, width, height, kind[, stream]): height
 * is in r9 and kind is the seventh argument, on the stack above the return address. */
SEC("uprobe")
int BPF_UPROBE(gds_cudart_copy2d_entry, void* dst, u64 dpitch, const void* src, u64 spitch,
               u64 width) {
  u64 height = ctx->r9;
  int kind = 0;
  bpf_probe_read_user(&kind, sizeof(kind), (void*)(ctx->sp + 8));
  return gds_call_begin(datacrumbs_cookie_event_id(ctx), width * height, (u64)kind, height,
                        (u64)dst, 0);
}

/* Driver API copies (dst, src, bytes, ...). The direction comes from the function, so there is one
 * entry program per direction:
 *   gds_cu_copy_entry       cuMemcpy, cuMemcpyAsync, cuMemcpyAsync_ptsz (4, unified)
 *   gds_cu_copy_htod_entry  cuMemcpyHtoD_v2, cuMemcpyHtoDAsync_v2, cuMemcpyHtoDAsync_v2_ptsz (1)
 *   gds_cu_copy_dtoh_entry  cuMemcpyDtoH_v2, cuMemcpyDtoHAsync_v2 (2)
 *   gds_cu_copy_dtod_entry  cuMemcpyDtoD_v2, cuMemcpyDtoDAsync_v2 (3) */
#define GDS_CU_COPY_ENTRY(name, kind)                                                     \
  SEC("uprobe")                                                                           \
  int BPF_UPROBE(name, u64 dst, u64 src, u64 bytes) {                                     \
    return gds_call_begin(datacrumbs_cookie_event_id(ctx), bytes, (kind), 0, dst, 0); \
  }
GDS_CU_COPY_ENTRY(gds_cu_copy_entry, 4)
GDS_CU_COPY_ENTRY(gds_cu_copy_htod_entry, 1)
GDS_CU_COPY_ENTRY(gds_cu_copy_dtoh_entry, 2)
GDS_CU_COPY_ENTRY(gds_cu_copy_dtod_entry, 3)

/* cuMemcpyBatchAsync and cuMemcpyBatchAsync_v2(dsts, srcs, sizes, count, ...): one call carries
 * count copies (KvikIO moves its small POSIX reads to the GPU this way). size = sum of sizes[]
 * (first GDS_ARRAY_MAX), buf = dsts[0], kind unknown (4). */
SEC("uprobe")
int BPF_UPROBE(gds_cu_copy_batch_entry, const u64* dsts, const u64* srcs, const u64* sizes,
               u64 count) {
  u64 d0 = 0;
  if (dsts) bpf_probe_read_user(&d0, sizeof(d0), dsts);
  u64 total = 0;
  for (int i = 0; i < GDS_ARRAY_MAX; i++) {
    if ((u64)i >= count) break;
    u64 v = 0;
    if (bpf_probe_read_user(&v, sizeof(v), (const char*)sizes + i * sizeof(v)) != 0) break;
    total += v;
  }
  return gds_call_begin(datacrumbs_cookie_event_id(ctx), total, 4, 0, d0, 0);
}

#endif  // DATACRUMBS_ENABLE
