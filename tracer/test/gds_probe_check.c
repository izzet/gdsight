// gds_probe_check: calls every function GDSight probes, once each, with distinctive arguments, and
// writes the calls it made as JSON lines (the manifest). check_trace.py then finds each call in the
// trace and compares its recorded arguments with the manifest.
//
//   gds_probe_check <data-file> <manifest.jsonl>
//
// The data file should be on a GDS-capable mount (ext4 data=ordered on local NVMe); it is created
// or overwritten, 64 MiB. Build (gcc, so libcudart is linked dynamically and its probes see the
// calls; nvcc would link it statically):
//
//   gcc -O2 -o gds_probe_check gds_probe_check.c -I$CUDA_HOME/include
//       -L$CUDA_HOME/lib64 -L$CUDA_HOME/lib64/stubs -lcufile -lcudart -lcuda -pthread   (one line)
//
// Each manifest line also carries the call's own wall time (wall_ns): DataCrumbs drops calls
// shorter than its skip threshold (1 us by default), so a very short call missing from the trace
// is expected rather than a probe failure.
#define _GNU_SOURCE
#include <cuda.h>
#include <cuda_runtime.h>
#include <cufile.h>
#include <errno.h>
#include <pthread.h>
#include <fcntl.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>
#include <time.h>
#include <unistd.h>

#define KiB (1024ull)
#define MiB (1024ull * 1024ull)
#define FILE_SIZE (64 * MiB)
#define DEVBUF_SIZE (32 * MiB)
#define BATCH_NR 4

static FILE* manifest;
static struct timespec t0;

static void die(const char* what, long code) {
  fprintf(stderr, "gds_probe_check: %s failed (%ld)\n", what, code);
  exit(1);
}
#define CUFILE_OK(call)                                              \
  do {                                                               \
    CUfileError_t e_ = (call);                                       \
    if (e_.err != CU_FILE_SUCCESS) die(#call, (long)e_.err);         \
  } while (0)
#define CUDA_OK(call)                                                \
  do {                                                               \
    cudaError_t e_ = (call);                                         \
    if (e_ != cudaSuccess) die(#call, (long)e_);                     \
  } while (0)
#define CU_OK(call)                                                  \
  do {                                                               \
    CUresult e_ = (call);                                            \
    if (e_ != CUDA_SUCCESS) die(#call, (long)e_);                    \
  } while (0)

static inline void tick(void) { clock_gettime(CLOCK_MONOTONIC, &t0); }
static inline unsigned long long tock(void) {
  struct timespec t1;
  clock_gettime(CLOCK_MONOTONIC, &t1);
  return (unsigned long long)(t1.tv_sec - t0.tv_sec) * 1000000000ull +
         (unsigned long long)(t1.tv_nsec - t0.tv_nsec);
}

// One manifest line. Fields left at ~0 are omitted. kind: call | entry | done.
#define NONE (~0ull)
static void record(const char* name, const char* kind, unsigned long long size,
                   unsigned long long offset, unsigned long long count, unsigned long long buf,
                   unsigned long long entry, unsigned long long cookie, unsigned long long wall_ns,
                   int io) {
  fprintf(manifest, "{\"name\":\"%s\",\"kind\":\"%s\"", name, kind);
  if (size != NONE) fprintf(manifest, ",\"size\":%llu", size);
  // A CUDA copy has no offset: the argument is its cudaMemcpyKind ("kind" in the trace; the manifest
  // uses "kind" for call | entry | done).
  if (offset != NONE)
    fprintf(manifest, ",\"%s\":%llu", strstr(name, "Memcpy") ? "copy_kind" : "offset", offset);
  if (count != NONE) fprintf(manifest, ",\"count\":%llu", count);
  if (buf != NONE) fprintf(manifest, ",\"buf\":%llu", buf);
  if (entry != NONE) fprintf(manifest, ",\"entry\":%llu", entry);
  if (cookie != NONE) fprintf(manifest, ",\"cookie\":%llu", cookie);
  if (wall_ns != NONE) fprintf(manifest, ",\"wall_ns\":%llu", wall_ns);
  fprintf(manifest, ",\"io\":%s}\n", io ? "true" : "false");
}

// A thread doing small buffered reads of another file while the main thread is inside a cuFile
// call: the process has exactly one call in flight, so GDSight attributes those reads to it through
// the per-process path (the one cuFile's own I/O threads rely on on real GDS).
static volatile int helper_stop;
static long helper_reads;
static void* helper_reader(void* path) {
  int fd = open((const char*)path, O_RDONLY);
  if (fd < 0) return NULL;
  char b[4096];
  while (!helper_stop) {
    if (pread(fd, b, sizeof(b), 0) > 0) helper_reads++;
  }
  close(fd);
  return NULL;
}

static void fill_file(const char* path) {
  int fd = open(path, O_CREAT | O_TRUNC | O_WRONLY, 0644);
  if (fd < 0) die("open (fill)", errno);
  char* chunk = malloc(MiB);
  for (unsigned long long i = 0; i < MiB; i++) chunk[i] = (char)(i * 7 + 3);
  for (unsigned long long off = 0; off < FILE_SIZE; off += MiB)
    if (pwrite(fd, chunk, MiB, (off_t)off) != (ssize_t)MiB) die("pwrite (fill)", errno);
  if (fsync(fd) != 0) die("fsync (fill)", errno);
  close(fd);
  free(chunk);
}

int main(int argc, char** argv) {
  if (argc != 3) {
    fprintf(stderr, "usage: %s <data-file> <manifest.jsonl>\n", argv[0]);
    return 2;
  }
  manifest = fopen(argv[2], "w");
  if (!manifest) die("fopen manifest", errno);
  // First line: the process to look for in a trace of every process.
  fprintf(manifest, "{\"pid\":%d}\n", (int)getpid());
  fill_file(argv[1]);

  CUDA_OK(cudaSetDevice(0));
  CUDA_OK(cudaFree(0));  // create the primary context, which the driver-API copies use
  CUFILE_OK(cuFileDriverOpen());

  int fd = open(argv[1], O_RDWR | O_DIRECT);
  if (fd < 0) die("open O_DIRECT", errno);
  CUfileDescr_t descr;
  memset(&descr, 0, sizeof(descr));
  descr.handle.fd = fd;
  descr.type = CU_FILE_HANDLE_TYPE_OPAQUE_FD;
  CUfileHandle_t fh;
  unsigned long long w;
  tick();
  CUFILE_OK(cuFileHandleRegister(&fh, &descr));
  w = tock();
  record("cuFileHandleRegister", "call", NONE, NONE, NONE, NONE, NONE, NONE, w, 0);
  // The registered file and its handle: every cuFile call below should carry fh, and
  // cuFileHandleRegister the file's device and inode as stat(2) gives them.
  struct stat st;
  if (fstat(fd, &st) != 0) die("fstat", errno);
  fprintf(manifest, "{\"file\":\"%s\",\"dev\":%llu,\"ino\":%llu,\"fh\":%llu}\n", argv[1],
          (unsigned long long)st.st_dev, (unsigned long long)st.st_ino,
          (unsigned long long)(uintptr_t)fh);

  char* dev = NULL;
  CUDA_OK(cudaMalloc((void**)&dev, DEVBUF_SIZE));
  tick();
  CUFILE_OK(cuFileBufRegister(dev, DEVBUF_SIZE, 0));
  w = tock();
  record("cuFileBufRegister", "call", DEVBUF_SIZE, NONE, NONE, (uintptr_t)dev, NONE, NONE, w, 0);

  // ---- synchronous reads and writes: buf is bufPtr_base + bufPtr_offset ----
  // The 16 MiB read is over cuFile's parallel I/O threshold (8 MiB by default), so cuFile splits
  // it across its own I/O threads: that exercises correlation from threads other than the caller.
  struct { unsigned long long size, file_off, buf_off; } reads[] = {
      {4 * KiB, 0, 0}, {68 * KiB, 1 * MiB, 64 * KiB}, {1 * MiB, 8 * MiB, 2 * MiB},
      {16 * MiB, 48 * MiB, 16 * MiB}};
  for (unsigned i = 0; i < sizeof(reads) / sizeof(reads[0]); i++) {
    tick();
    ssize_t n = cuFileRead(fh, dev, reads[i].size, (off_t)reads[i].file_off, (off_t)reads[i].buf_off);
    w = tock();
    if (n != (ssize_t)reads[i].size) die("cuFileRead", (long)n);
    record("cuFileRead", "call", reads[i].size, reads[i].file_off, NONE,
           (uintptr_t)dev + reads[i].buf_off, NONE, NONE, w, 1);
  }
  {
    char helper_path[4096];
    snprintf(helper_path, sizeof(helper_path), "%s.helper", argv[1]);
    int hf = open(helper_path, O_CREAT | O_TRUNC | O_WRONLY, 0644);
    if (hf < 0) die("open helper file", errno);
    char page[4096];
    memset(page, 7, sizeof(page));
    if (write(hf, page, sizeof(page)) != (ssize_t)sizeof(page)) die("write helper file", errno);
    close(hf);
    pthread_t helper;
    helper_stop = 0;
    if (pthread_create(&helper, NULL, helper_reader, helper_path) != 0) die("pthread_create", 0);
    while (helper_reads == 0) usleep(100);
    tick();
    ssize_t n = cuFileRead(fh, dev, 2 * MiB, (off_t)(56 * MiB), (off_t)(8 * MiB));
    w = tock();
    helper_stop = 1;
    pthread_join(helper, NULL);
    if (n != (ssize_t)(2 * MiB)) die("cuFileRead (with helper thread)", (long)n);
    fprintf(manifest,
            "{\"name\":\"cuFileRead\",\"kind\":\"call\",\"size\":%llu,\"offset\":%llu,"
            "\"buf\":%llu,\"wall_ns\":%llu,\"io\":true,\"other_thread\":true}\n",
            2 * MiB, 56 * MiB, (unsigned long long)(uintptr_t)dev + 8 * MiB, w);
  }
  tick();
  ssize_t nw = cuFileWrite(fh, dev, 132 * KiB, (off_t)(16 * MiB), (off_t)(128 * KiB));
  w = tock();
  if (nw != (ssize_t)(132 * KiB)) die("cuFileWrite", (long)nw);
  record("cuFileWrite", "call", 132 * KiB, 16 * MiB, NONE, (uintptr_t)dev + 128 * KiB, NONE, NONE,
         w, 1);

  // ---- stream (async) reads and writes: arguments are passed by pointer ----
  cudaStream_t stream;
  CUDA_OK(cudaStreamCreate(&stream));
  {
    size_t size = 192 * KiB;
    off_t file_off = 24 * MiB, buf_off = 0;
    ssize_t done = 0;
    tick();
    CUFILE_OK(cuFileReadAsync(fh, dev, &size, &file_off, &buf_off, &done, stream));
    w = tock();
    CUDA_OK(cudaStreamSynchronize(stream));
    if (done != (ssize_t)size) die("cuFileReadAsync result", (long)done);
    record("cuFileReadAsync", "call", size, (unsigned long long)file_off, NONE, (uintptr_t)dev,
           NONE, NONE, w, 1);
  }
  {
    size_t size = 260 * KiB;
    off_t file_off = 32 * MiB, buf_off = 0;
    ssize_t done = 0;
    tick();
    CUFILE_OK(cuFileWriteAsync(fh, dev, &size, &file_off, &buf_off, &done, stream));
    w = tock();
    CUDA_OK(cudaStreamSynchronize(stream));
    if (done != (ssize_t)size) die("cuFileWriteAsync result", (long)done);
    record("cuFileWriteAsync", "call", size, (unsigned long long)file_off, NONE, (uintptr_t)dev,
           NONE, NONE, w, 1);
  }

  // ---- batch: one record per entry at submit, one per completed cookie at GetStatus ----
  {
    CUfileBatchHandle_t batch;
    CUFILE_OK(cuFileBatchIOSetUp(&batch, BATCH_NR));
    CUfileIOParams_t params[BATCH_NR];
    memset(params, 0, sizeof(params));
    const unsigned long long mult[BATCH_NR] = {5, 7, 11, 13};
    unsigned long long total = 0;
    for (unsigned i = 0; i < BATCH_NR; i++) {
      params[i].mode = CUFILE_BATCH;
      params[i].fh = fh;
      params[i].opcode = CUFILE_READ;
      params[i].u.batch.devPtr_base = dev;
      params[i].u.batch.devPtr_offset = (off_t)(i * MiB);
      params[i].u.batch.file_offset = (off_t)(40 * MiB + i * MiB);
      params[i].u.batch.size = mult[i] * 4 * KiB;
      // Entry 0's cookie is 0, a legal value (gdsio uses slot numbers 0..3; a caller that leaves
      // cookies unset passes 0 for all): its completion must still be recorded.
      params[i].cookie = i == 0 ? NULL : (void*)(uintptr_t)(0xC0C1E000ull + i);
      total += params[i].u.batch.size;
    }
    tick();
    CUFILE_OK(cuFileBatchIOSubmit(batch, BATCH_NR, params, 0));
    w = tock();
    record("cuFileBatchIOSubmit", "call", total, 40 * MiB, BATCH_NR, NONE, NONE, NONE, w, 1);
    for (unsigned i = 0; i < BATCH_NR; i++)
      record("cuFileBatchIOSubmit", "entry", params[i].u.batch.size,
             (unsigned long long)params[i].u.batch.file_offset, NONE, NONE, i,
             (uintptr_t)params[i].cookie, NONE, 0);
    unsigned got = 0;
    CUfileIOEvents_t events[BATCH_NR];
    for (int spins = 0; got < BATCH_NR && spins < 100000; spins++) {
      unsigned nr = BATCH_NR - got;
      struct timespec timeout = {1, 0};
      CUFILE_OK(cuFileBatchIOGetStatus(batch, 0, &nr, events, &timeout));
      for (unsigned j = 0; j < nr; j++) {
        if (events[j].status != CUFILE_COMPLETE) die("batch entry status", (long)events[j].status);
        record("cuFileBatchIOGetStatus", "done", NONE, NONE, NONE, NONE, NONE,
               (uintptr_t)events[j].cookie, NONE, 0);
      }
      got += nr;
    }
    if (got != BATCH_NR) die("batch completion", (long)got);
    cuFileBatchIODestroy(batch);
  }

  // ---- CUDA runtime copies: size = bytes, kind = cudaMemcpyKind, buf = destination ----
  char* host = NULL;
  CUDA_OK(cudaMallocHost((void**)&host, 4 * MiB));
  char* dev2 = NULL;
  CUDA_OK(cudaMalloc((void**)&dev2, 4 * MiB));
  tick();
  CUDA_OK(cudaMemcpy(dev2, host, 12 * KiB, cudaMemcpyHostToDevice));
  w = tock();
  record("cudaMemcpy", "call", 12 * KiB, 1, NONE, (uintptr_t)dev2, NONE, NONE, w, 0);
  tick();
  CUDA_OK(cudaMemcpy(host, dev2, 20 * KiB, cudaMemcpyDeviceToHost));
  w = tock();
  record("cudaMemcpy", "call", 20 * KiB, 2, NONE, (uintptr_t)host, NONE, NONE, w, 0);
  tick();
  CUDA_OK(cudaMemcpyAsync(dev, dev2, 28 * KiB, cudaMemcpyDeviceToDevice, stream));
  w = tock();
  record("cudaMemcpyAsync", "call", 28 * KiB, 3, NONE, (uintptr_t)dev, NONE, NONE, w, 0);
  CUDA_OK(cudaStreamSynchronize(stream));
  // 2-D: height is the sixth argument (r9) and kind the seventh (on the stack); count = height.
  tick();
  CUDA_OK(cudaMemcpy2D(dev2, 8 * KiB, host, 4 * KiB, 4 * KiB, 17, cudaMemcpyHostToDevice));
  w = tock();
  record("cudaMemcpy2D", "call", 4 * KiB * 17, 1, 17, (uintptr_t)dev2, NONE, NONE, w, 0);
  tick();
  CUDA_OK(cudaMemcpy2DAsync(host, 2 * KiB, dev2, 8 * KiB, 2 * KiB, 9, cudaMemcpyDeviceToHost,
                            stream));
  w = tock();
  record("cudaMemcpy2DAsync", "call", 2 * KiB * 9, 2, 9, (uintptr_t)host, NONE, NONE, w, 0);
  CUDA_OK(cudaStreamSynchronize(stream));

  // ---- CUDA driver copies: the kind is implied by the function ----
  CUdeviceptr d1 = (CUdeviceptr)(uintptr_t)dev2, d0 = (CUdeviceptr)(uintptr_t)dev;
  CUstream cs = (CUstream)stream;
  tick();
  CU_OK(cuMemcpyHtoD(d1, host, 36 * KiB));
  w = tock();
  record("cuMemcpyHtoD_v2", "call", 36 * KiB, 1, NONE, d1, NONE, NONE, w, 0);
  tick();
  CU_OK(cuMemcpyDtoH(host, d1, 44 * KiB));
  w = tock();
  record("cuMemcpyDtoH_v2", "call", 44 * KiB, 2, NONE, (uintptr_t)host, NONE, NONE, w, 0);
  tick();
  CU_OK(cuMemcpyDtoD(d0, d1, 52 * KiB));
  w = tock();
  record("cuMemcpyDtoD_v2", "call", 52 * KiB, 3, NONE, d0, NONE, NONE, w, 0);
  tick();
  CU_OK(cuMemcpy(d1, (CUdeviceptr)(uintptr_t)host, 60 * KiB));
  w = tock();
  record("cuMemcpy", "call", 60 * KiB, 4, NONE, d1, NONE, NONE, w, 0);
  tick();
  CU_OK(cuMemcpyHtoDAsync(d1, host, 76 * KiB, cs));
  w = tock();
  record("cuMemcpyHtoDAsync_v2", "call", 76 * KiB, 1, NONE, d1, NONE, NONE, w, 0);
  tick();
  CU_OK(cuMemcpyDtoHAsync(host, d1, 84 * KiB, cs));
  w = tock();
  record("cuMemcpyDtoHAsync_v2", "call", 84 * KiB, 2, NONE, (uintptr_t)host, NONE, NONE, w, 0);
  tick();
  CU_OK(cuMemcpyDtoDAsync(d0, d1, 92 * KiB, cs));
  w = tock();
  record("cuMemcpyDtoDAsync_v2", "call", 92 * KiB, 3, NONE, d0, NONE, NONE, w, 0);
  tick();
  CU_OK(cuMemcpyAsync(d1, d0, 100 * KiB, cs));
  w = tock();
  record("cuMemcpyAsync", "call", 100 * KiB, 4, NONE, d1, NONE, NONE, w, 0);
  CUDA_OK(cudaStreamSynchronize(stream));

  tick();
  CUFILE_OK(cuFileBufDeregister(dev));
  w = tock();
  record("cuFileBufDeregister", "call", NONE, NONE, NONE, (uintptr_t)dev, NONE, NONE, w, 0);

  cuFileHandleDeregister(fh);
  close(fd);
  cuFileDriverClose();
  cudaStreamDestroy(stream);
  cudaFreeHost(host);
  cudaFree(dev2);
  cudaFree(dev);
  fclose(manifest);
  printf("gds_probe_check: done, manifest %s\n", argv[2]);
  return 0;
}
