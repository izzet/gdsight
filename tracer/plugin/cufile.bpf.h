// SPDX-License-Identifier: MIT
#ifndef GDSIGHT_TRACER_PLUGIN_CUFILE_BPF_H
#define GDSIGHT_TRACER_PLUGIN_CUFILE_BPF_H

/* What a gdsight_cufile record describes. */
#define GDSIGHT_CUFILE_CALL 0        /* one library call, entry to return */
#define GDSIGHT_CUFILE_BATCH_ENTRY 1 /* one CUfileIOParams_t of a cuFileBatchIOSubmit */
#define GDSIGHT_CUFILE_BATCH_DONE 2  /* one completion reaped by cuFileBatchIOGetStatus */

/* Shared by the BPF programs and the decoder. Starts with the datacrumbs_event_header_t fields.
 *
 *   call:        size and offset of the request (for CUDA copies, offset is the cudaMemcpyKind),
 *                count (batch submit: entries; 2-D copy: rows), buf (the application buffer or
 *                copy destination), corr_id (cuFile I/O calls only), fh (the CUfileHandle_t of
 *                cuFileRead/Write and their Async forms, and the one cuFileHandleRegister returns)
 *   batch entry: size, offset, cookie and fh of entry number `entry`, corr_id of the submit
 *   batch done:  cookie of the entry that completed
 *
 * cuFileHandleRegister also records the file behind the descriptor it registers: dev (the kernel's
 * dev_t of its file system, s_dev) and ino. A handle's calls are matched to their file by fh, and
 * the file to its extent map by device and inode, without paths. */
struct gdsight_cufile_event_t {
  unsigned int type;
  unsigned long long id;
  unsigned long long event_id;
  unsigned long long ts;
  unsigned long long dur;
  unsigned long long size;
  unsigned long long offset;
  unsigned long long count;
  unsigned long long corr_id;
  unsigned long long buf;
  unsigned long long cookie;
  unsigned int kind;
  unsigned int entry;
  unsigned long long fh;
  unsigned long long dev;
  unsigned long long ino;
};

#endif  // GDSIGHT_TRACER_PLUGIN_CUFILE_BPF_H
