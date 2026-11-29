// h2h_kind.cu — cost of a small host-to-host cudaMemcpy (both malloc'd) by cudaMemcpyKind, against memcpy.
// Under HMM the GDS VFD labels host buffers as device memory and issues these as cudaMemcpyDeviceToDevice.
// Build: nvcc -O2 -o h2h_kind h2h_kind.cu ; Usage: h2h_kind [N] [SIZE]
#include <cuda_runtime.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>
static double now(void) { struct timespec t; clock_gettime(CLOCK_MONOTONIC, &t); return t.tv_sec + t.tv_nsec * 1e-9; }
int main(int argc, char **argv)
{
    int n = argc > 1 ? atoi(argv[1]) : 65536, sz = argc > 2 ? atoi(argv[2]) : 1024;
    size_t bytes = (size_t)n * sz;
    char *a = (char *)malloc(bytes), *b = (char *)malloc(bytes);
    for (size_t i = 0; i < bytes; i++) a[i] = (char)(i * 7);
    cudaFree(0);
    const char *kn[] = {"H2H", "H2D", "D2H", "D2D", "Default", "memcpy"};
    int ks[] = {0, 3, 4, 5};
    for (int j = 0; j < 4; j++) {
        int k = ks[j]; memset(b, 0, bytes); cudaError_t e = cudaSuccess;
        double t0 = now();
        for (int i = 0; i < n && e == cudaSuccess; i++) {
            if (k == 5) memcpy(b + (size_t)i * sz, a + (size_t)i * sz, sz);
            else e = cudaMemcpy(b + (size_t)i * sz, a + (size_t)i * sz, sz, (cudaMemcpyKind)k);
        }
        cudaDeviceSynchronize(); double dt = now() - t0;
        printf("{\"kind\": \"%s\", \"n\": %d, \"size\": %d, \"total_s\": %.4f, \"us_per_copy\": %.3f, \"err\": %d, \"ok\": %s}\n",
               kn[k], n, sz, dt, dt / n * 1e6, (int)e, (e == cudaSuccess && !memcmp(a, b, bytes)) ? "true" : "false");
    }
    return 0;
}
