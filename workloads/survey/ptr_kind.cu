// ptr_kind.cu — what cudaPointerGetAttributes reports for host memory, and what a 1 KiB cudaMemcpy costs with
// each cudaMemcpyKind when the source is malloc'd host memory (as an HDF5 chunk-cache buffer is) and the
// destination is cudaMalloc'd. Explains the "kind 3" copies in F5.
// Build: nvcc -O2 -o ptr_kind ptr_kind.cu
#include <cuda_runtime.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>
static double now(void) { struct timespec t; clock_gettime(CLOCK_MONOTONIC, &t); return t.tv_sec + t.tv_nsec * 1e-9; }
static void attr(const char *name, const void *p)
{
    cudaPointerAttributes a; memset(&a, 0, sizeof a);
    cudaError_t e = cudaPointerGetAttributes(&a, p);
    printf("{\"ptr\": \"%s\", \"err\": %d, \"type\": %d, \"device\": %d, \"devicePointer_null\": %s, \"hostPointer_null\": %s}\n",
           name, (int)e, (int)a.type, a.device, a.devicePointer ? "false" : "true", a.hostPointer ? "false" : "true");
}
int main(int argc, char **argv)
{
    int n = argc > 1 ? atoi(argv[1]) : 65536, sz = argc > 2 ? atoi(argv[2]) : 1024;
    int pma = 0, pmaHPT = 0, cma = 0;
    cudaDeviceGetAttribute(&pma, cudaDevAttrPageableMemoryAccess, 0);
    cudaDeviceGetAttribute(&pmaHPT, cudaDevAttrPageableMemoryAccessUsesHostPageTables, 0);
    cudaDeviceGetAttribute(&cma, cudaDevAttrConcurrentManagedAccess, 0);
    printf("{\"pageableMemoryAccess\": %d, \"usesHostPageTables\": %d, \"concurrentManagedAccess\": %d}\n", pma, pmaHPT, cma);
    size_t bytes = (size_t)n * sz;
    char *h = (char *)malloc(bytes), *hp; memset(h, 1, bytes);
    cudaMallocHost((void **)&hp, bytes); memset(hp, 1, bytes);
    char *d; cudaMalloc((void **)&d, bytes);
    attr("malloc", h); attr("cudaMallocHost", hp); attr("cudaMalloc", d);
    static char stackbuf[4096]; attr("static", stackbuf);
    const char *kn[] = {"H2H", "H2D", "D2H", "D2D", "Default"};
    for (int pinned = 0; pinned < 2; pinned++) {
        char *src = pinned ? hp : h;
        for (int k = 1; k <= 4; k += (k == 1 ? 2 : 1)) {  // H2D, D2D, Default
            cudaMemcpy(d, src, sz, (cudaMemcpyKind)k); cudaDeviceSynchronize();
            double t0 = now(); cudaError_t e = cudaSuccess;
            for (int i = 0; i < n && e == cudaSuccess; i++) e = cudaMemcpy(d + (size_t)i * sz, src + (size_t)i * sz, sz, (cudaMemcpyKind)k);
            cudaDeviceSynchronize(); double dt = now() - t0;
            // verify
            char *back = (char *)malloc(bytes); cudaMemset(d, 0, 0); cudaMemcpy(back, d, bytes, cudaMemcpyDeviceToHost);
            int ok = e == cudaSuccess && memcmp(back, src, bytes) == 0; free(back);
            printf("{\"src\": \"%s\", \"kind\": \"%s\", \"n\": %d, \"size\": %d, \"total_s\": %.4f, \"us_per_copy\": %.2f, \"err\": %d, \"ok\": %s}\n",
                   pinned ? "pinned" : "malloc", kn[k], n, sz, dt, dt / n * 1e6, (int)e, ok ? "true" : "false");
            cudaMemset(d, 0, bytes);
        }
    }
    return 0;
}
