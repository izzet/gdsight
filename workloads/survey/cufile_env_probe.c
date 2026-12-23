// cufile_env_probe.c — what cuFile configuration a process actually got. Opens the driver, prints the driver
// properties (P2PDMA status bit, compat flag, direct-I/O and cache sizes), then reads SIZE bytes of FILE into a
// registered GPU buffer and reports time, the process's thread count, and the nvidia-fs read counter delta
// (which moves only when nvidia-fs, not P2PDMA or compat mode, carries the I/O).
// Used to test DeepSpeed's putenv("CUFILE_ENV_PATH_JSON=$PWD/local_cufile.json") (no shell expansion).
// Usage: cufile_env_probe FILE [SIZE_MiB=256] [SET_MAX_DIRECT_IO_KB]
// Build: gcc -O2 -o cufile_env_probe cufile_env_probe.c -I$CUDA/include -L$CUDA/lib64 -lcufile -lcudart
#define _GNU_SOURCE
#include <cufile.h>
#include <cuda_runtime.h>
#include <dirent.h>
#include <fcntl.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>
#include <unistd.h>

static double now(void) { struct timespec t; clock_gettime(CLOCK_MONOTONIC, &t); return t.tv_sec + t.tv_nsec * 1e-9; }
static long nvfs_reads(void)
{
    FILE *f = fopen("/proc/driver/nvidia-fs/stats", "r"); char line[512]; long v = -1;
    if (!f) return -1;
    while (fgets(line, sizeof line, f))
        if (strncmp(line, "Reads", 5) == 0) { char *p = strstr(line, "n="); if (p) v = atol(p + 2); break; }
    fclose(f); return v;
}
static int nthreads(void)
{
    DIR *d = opendir("/proc/self/task"); struct dirent *e; int n = 0;
    while ((e = readdir(d))) if (e->d_name[0] != '.') n++;
    closedir(d); return n;
}

int main(int argc, char **argv)
{
    if (argc < 2) { fprintf(stderr, "usage: %s FILE [SIZE_MiB] [SET_MAX_DIRECT_IO_KB]\n", argv[0]); return 2; }
    size_t size = (size_t)(argc > 2 ? atol(argv[2]) : 256) << 20;
    const char *env = getenv("CUFILE_ENV_PATH_JSON");
    cudaSetDevice(0); cudaFree(0);
    CUfileError_t st = cuFileDriverOpen();
    if (st.err != CU_FILE_SUCCESS) { printf("{\"env\": \"%s\", \"driver_open\": %d}\n", env ? env : "", st.err); return 1; }
    if (argc > 3) cuFileDriverSetMaxDirectIOSize((size_t)atol(argv[3]));
    CUfileDrvProps_t p; memset(&p, 0, sizeof p); cuFileDriverGetProperties(&p);

    void *d; cudaMalloc(&d, size);
    cuFileBufRegister(d, size, 0);
    int fd = open(argv[1], O_RDONLY | O_DIRECT);
    CUfileDescr_t desc; memset(&desc, 0, sizeof desc); desc.handle.fd = fd; desc.type = CU_FILE_HANDLE_TYPE_OPAQUE_FD;
    CUfileHandle_t h; st = cuFileHandleRegister(&h, &desc);
    int th0 = nthreads(); long r0 = nvfs_reads();
    double t0 = now(); ssize_t n = st.err == CU_FILE_SUCCESS ? cuFileRead(h, d, size, 0, 0) : -1; double dt = now() - t0;
    long r1 = nvfs_reads(); int th1 = nthreads();
    printf("{\"env\": \"%s\", \"p2pdma_bit\": %d, \"nvme_bit\": %d, \"allow_compat\": %d, \"poll\": %d, "
           "\"max_direct_io_kb\": %zu, \"max_device_cache_kb\": %u, \"per_buffer_cache_kb\": %u, "
           "\"max_pinned_kb\": %u, \"handle_err\": %d, \"read_bytes\": %zd, \"read_s\": %.3f, \"GB_s\": %.2f, "
           "\"threads_before\": %d, \"threads_after\": %d, \"nvfs_reads_delta\": %ld}\n",
           env ? env : "", !!(p.nvfs.dstatusflags & (1u << CU_FILE_NVME_P2P_SUPPORTED)),
           !!(p.nvfs.dstatusflags & (1u << CU_FILE_NVME_SUPPORTED)), !!(p.nvfs.dcontrolflags & (1u << CU_FILE_ALLOW_COMPAT_MODE)),
           !!(p.nvfs.dcontrolflags & (1u << CU_FILE_USE_POLL_MODE)), p.nvfs.max_direct_io_size, p.max_device_cache_size,
           p.per_buffer_cache_size, p.max_device_pinned_mem_size, st.err, n, dt, n > 0 ? n / dt / 1e9 : 0, th0, th1,
           (r0 >= 0 && r1 >= 0) ? r1 - r0 : -1);
    if (st.err == CU_FILE_SUCCESS) cuFileHandleDeregister(h);
    close(fd); cuFileBufDeregister(d); cudaFree(d); cuFileDriverClose();
    return 0;
}
