// cufile_open_time.c — time cuFileDriverOpen (after the CUDA context exists) and the first cuFileHandleRegister.
// Run with CUFILE_ENV_PATH_JSON pointing at a P2PDMA or nvidia-fs config to compare transports.
// Build: gcc -O2 -o cufile_open_time cufile_open_time.c -I$CUDA/include -L$CUDA/lib64 -lcufile -lcudart
#define _GNU_SOURCE
#include <cufile.h>
#include <cuda_runtime.h>
#include <fcntl.h>
#include <stdio.h>
#include <string.h>
#include <time.h>
#include <unistd.h>
static double now(void) { struct timespec t; clock_gettime(CLOCK_MONOTONIC, &t); return t.tv_sec + t.tv_nsec * 1e-9; }
int main(int argc, char **argv)
{
    double t0 = now(); cudaSetDevice(0); cudaFree(0); double t1 = now();
    CUfileError_t st = cuFileDriverOpen(); double t2 = now();
    int fd = open(argc > 1 ? argv[1] : "/mnt/nvme1/gdsight-survey/h5/contig.h5", O_RDONLY | O_DIRECT);
    CUfileDescr_t d; memset(&d, 0, sizeof d); d.handle.fd = fd; d.type = CU_FILE_HANDLE_TYPE_OPAQUE_FD;
    CUfileHandle_t h; CUfileError_t st2 = cuFileHandleRegister(&h, &d); double t3 = now();
    CUfileDrvProps_t p; memset(&p, 0, sizeof p); cuFileDriverGetProperties(&p);
    printf("{\"env\": \"%s\", \"p2pdma_bit\": %d, \"cuda_init_s\": %.3f, \"driver_open_s\": %.3f, \"first_handle_s\": %.4f, \"err\": [%d, %d]}\n",
           getenv("CUFILE_ENV_PATH_JSON") ? getenv("CUFILE_ENV_PATH_JSON") : "", !!(p.nvfs.dstatusflags & (1u << CU_FILE_NVME_P2P_SUPPORTED)),
           t1 - t0, t2 - t1, t3 - t2, st.err, st2.err);
    cuFileHandleDeregister(h); close(fd); cuFileDriverClose();
    return 0;
}
