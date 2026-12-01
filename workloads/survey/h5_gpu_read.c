// h5_gpu_read.c — read a whole 1-, 2- or 3-D HDF5 dataset into GPU memory through the GDS VFD in one H5Dread, the way Legate's
// GDS reader does, with the raw-data chunk cache at its default or a given size.
//
// Usage: h5_gpu_read FILE [RDCC_BYTES|default] [gds|sec2|gdshost]
//   gds:  H5Pset_fapl_gds(4096, 4096, 16 MiB) (Legate's settings), destination cudaMalloc'd
//   gdshost: gds driver, destination malloc'd host memory
//   sec2: default driver, destination host memory (baseline)
// Prints one JSON line: dataset shape, chunk shape, cache bytes, read time, GB/s, and a check of a few values
// (file written by legate_h5.py make: value = (row * cols + col) mod 2^24).
// Build: gcc -O2 -o h5_gpu_read h5_gpu_read.c -I$HDF5/include -I$VFD/include -I$CUDA/include
//        -L$HDF5/lib -L$VFD/lib -L$CUDA/lib64 -lhdf5 -lhdf5_vfd_gds -lcudart
#include <hdf5.h>
#include <H5FDgds.h>
#include <cuda_runtime.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>

static double now(void) { struct timespec t; clock_gettime(CLOCK_MONOTONIC, &t); return t.tv_sec + t.tv_nsec * 1e-9; }

int main(int argc, char **argv)
{
    if (argc < 2) { fprintf(stderr, "usage: %s FILE [RDCC_BYTES|default] [gds|sec2]\n", argv[0]); return 2; }
    const char *path = argv[1];
    const char *rdcc = argc > 2 ? argv[2] : "default";
    int gds = !(argc > 3 && strcmp(argv[3], "sec2") == 0);
    int hostdst = argc > 3 && strcmp(argv[3], "gdshost") == 0;

    hid_t fapl = H5Pcreate(H5P_FILE_ACCESS);
    if (gds && H5Pset_fapl_gds(fapl, 4096, 4096, 16 << 20) < 0) { fprintf(stderr, "set_fapl_gds failed\n"); return 1; }
    hid_t f = H5Fopen(path, H5F_ACC_RDONLY, fapl);
    hid_t dapl = H5Pcreate(H5P_DATASET_ACCESS);
    if (strcmp(rdcc, "default") != 0) H5Pset_chunk_cache(dapl, 521, (size_t)strtoull(rdcc, NULL, 10), 1.0);
    hid_t d = H5Dopen2(f, "data", dapl);
    hid_t s = H5Dget_space(d);
    hsize_t dims[3] = {0, 0, 0}, cdims[3] = {0, 0, 0};
    int nd = H5Sget_simple_extent_dims(s, dims, NULL);
    hid_t dcpl = H5Dget_create_plist(d);
    int chunked = H5Pget_layout(dcpl) == H5D_CHUNKED;
    if (chunked) H5Pget_chunk(dcpl, 3, cdims);
    size_t rd_slots = 0, rd_bytes = 0; double w0 = 0;
    hid_t dapl2 = H5Dget_access_plist(d);
    H5Pget_chunk_cache(dapl2, &rd_slots, &rd_bytes, &w0);
    size_t n = 1; for (int k = 0; k < nd; k++) n *= dims[k];
    size_t bytes = n * sizeof(float), rowlen = n / dims[0];  // rowlen: elements per index of the slowest dimension

    void *buf = NULL;
    if (gds && !hostdst) { if (cudaMalloc(&buf, bytes) != cudaSuccess) { fprintf(stderr, "cudaMalloc failed\n"); return 1; } }
    else buf = malloc(bytes);

    double t0 = now();
    herr_t e = H5Dread(d, H5T_NATIVE_FLOAT, H5S_ALL, H5S_ALL, H5P_DEFAULT, buf);
    if (gds) cudaDeviceSynchronize();
    double dt = now() - t0;

    // check: first value of rows 0, mid, last
    int ok = (e >= 0);
    hsize_t rows[3] = {0, dims[0] / 2, dims[0] - 1};
    for (int i = 0; i < 3 && ok; i++) {
        float v; size_t idx = (size_t)rows[i] * rowlen + 7;
        if (gds && !hostdst) cudaMemcpy(&v, (char *)buf + idx * sizeof(float), sizeof v, cudaMemcpyDeviceToHost);
        else v = ((float *)buf)[idx];
        float want = (float)((rows[i] * rowlen + 7) % (1 << 24));
        ok = ok && (v == want);
    }
    // full check: every element (outside the timed region)
    long bad = -1;
    if (ok && getenv("H5R_FULLCHECK") && strcmp(getenv("H5R_FULLCHECK"), "0") != 0) {
        float *h = (gds && !hostdst) ? (float *)malloc(bytes) : (float *)buf;
        if (gds && !hostdst) cudaMemcpy(h, buf, bytes, cudaMemcpyDeviceToHost);
        bad = 0;
        for (size_t i = 0; i < n; i++) if (h[i] != (float)(i % (1 << 24))) bad++;
        ok = bad == 0;
        if (gds && !hostdst) free(h);
    }
    printf("{\"workload\": \"h5_gpu_read\", \"file\": \"%s\", \"driver\": \"%s\", \"shape\": [%llu, %llu, %llu], "
           "\"chunk\": [%llu, %llu, %llu], \"rdcc_bytes\": %zu, \"read_s\": %.3f, \"GB_s\": %.3f, \"bad\": %ld, \"check\": %s}\n",
           strrchr(path, '/') ? strrchr(path, '/') + 1 : path, hostdst ? "gdshost" : gds ? "gds" : "sec2", (unsigned long long)dims[0],
           (unsigned long long)dims[1], (unsigned long long)dims[2], (unsigned long long)cdims[0], (unsigned long long)cdims[1], (unsigned long long)cdims[2], rd_bytes, dt,
           bytes / dt / 1e9, bad, ok ? "true" : "false");
    return ok ? 0 : 1;
}
