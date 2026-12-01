// h5_gpu_write.c — write a whole 2-D float32 dataset from GPU memory through the GDS VFD in one H5Dwrite (the write
// side of F5), with a given chunk shape, then verify every element by reading it back with the default driver.
//
// Usage: h5_gpu_write FILE ROWS COLS CHUNK_ROWS CHUNK_COLS [gds|gdshost|sec2] [RDCC_BYTES|default]
//   gds:     H5Pset_fapl_gds(4096, 4096, 16 MiB), source cudaMalloc'd
//   gdshost: gds driver, source malloc'd host memory
//   sec2:    default driver, source host memory (baseline)
//   CHUNK_ROWS = 0 writes a contiguous dataset.
// value = (row * cols + col) mod 2^24, as legate_h5.py make. Prints one JSON line (write time includes H5Fclose,
// i.e. flushing the chunk cache, and an fsync of the file).
// Build: gcc -O2 -o h5_gpu_write h5_gpu_write.c -I$HDF5/include -I$VFD/include -I$CUDA/include
//        -L$HDF5/lib -L$VFD/lib -L$CUDA/lib64 -lhdf5 -lhdf5_vfd_gds -lcudart
#include <hdf5.h>
#include <H5FDgds.h>
#include <cuda_runtime.h>
#include <fcntl.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>
#include <unistd.h>

static double now(void) { struct timespec t; clock_gettime(CLOCK_MONOTONIC, &t); return t.tv_sec + t.tv_nsec * 1e-9; }

int main(int argc, char **argv)
{
    if (argc < 6) { fprintf(stderr, "usage: %s FILE ROWS COLS CHUNK_ROWS CHUNK_COLS [gds|gdshost|sec2]\n", argv[0]); return 2; }
    const char *path = argv[1];
    hsize_t dims[2] = {strtoull(argv[2], NULL, 10), strtoull(argv[3], NULL, 10)};
    hsize_t cdims[2] = {strtoull(argv[4], NULL, 10), strtoull(argv[5], NULL, 10)};
    const char *mode = argc > 6 ? argv[6] : "gds";
    const char *rdcc = argc > 7 ? argv[7] : "default";
    int gds = strcmp(mode, "sec2") != 0, hostsrc = strcmp(mode, "gds") != 0;
    size_t n = (size_t)dims[0] * dims[1], bytes = n * sizeof(float);

    float *h = (float *)malloc(bytes);
    for (size_t i = 0; i < n; i++) h[i] = (float)(i % (1 << 24));
    void *buf = h;
    if (!hostsrc) {
        if (cudaMalloc(&buf, bytes) != cudaSuccess) { fprintf(stderr, "cudaMalloc failed\n"); return 1; }
        cudaMemcpy(buf, h, bytes, cudaMemcpyHostToDevice);
    }
    unlink(path);

    double t0 = now();
    hid_t fapl = H5Pcreate(H5P_FILE_ACCESS);
    if (gds && H5Pset_fapl_gds(fapl, 4096, 4096, 16 << 20) < 0) { fprintf(stderr, "set_fapl_gds failed\n"); return 1; }
    hid_t f = H5Fcreate(path, H5F_ACC_TRUNC, H5P_DEFAULT, fapl);
    hid_t s = H5Screate_simple(2, dims, NULL);
    hid_t dcpl = H5Pcreate(H5P_DATASET_CREATE);
    if (cdims[0]) { H5Pset_chunk(dcpl, 2, cdims); H5Pset_alloc_time(dcpl, H5D_ALLOC_TIME_EARLY); }
    hid_t dapl = H5Pcreate(H5P_DATASET_ACCESS);
    if (strcmp(rdcc, "default") != 0) H5Pset_chunk_cache(dapl, 521, (size_t)strtoull(rdcc, NULL, 10), 1.0);
    hid_t d = H5Dcreate2(f, "data", H5T_NATIVE_FLOAT, s, H5P_DEFAULT, dcpl, dapl);
    double t1 = now();
    herr_t e = H5Dwrite(d, H5T_NATIVE_FLOAT, H5S_ALL, H5S_ALL, H5P_DEFAULT, buf);
    double t2 = now();
    H5Dclose(d); H5Sclose(s); H5Pclose(dcpl); H5Fclose(f); H5Pclose(fapl);
    int fd = open(path, O_RDONLY); if (fd >= 0) { fsync(fd); close(fd); }
    double t3 = now();

    // verify with the default driver
    long bad = -1;
    if (e >= 0) {
        float *r = (float *)malloc(bytes);
        hid_t f2 = H5Fopen(path, H5F_ACC_RDONLY, H5P_DEFAULT), d2 = H5Dopen2(f2, "data", H5P_DEFAULT);
        if (H5Dread(d2, H5T_NATIVE_FLOAT, H5S_ALL, H5S_ALL, H5P_DEFAULT, r) >= 0) {
            bad = 0;
            for (size_t i = 0; i < n; i++) if (r[i] != h[i]) bad++;
        }
        H5Dclose(d2); H5Fclose(f2); free(r);
    }
    printf("{\"workload\": \"h5_gpu_write\", \"driver\": \"%s\", \"shape\": [%llu, %llu], \"chunk\": [%llu, %llu], "
           "\"create_s\": %.3f, \"h5dwrite_s\": %.3f, \"close_fsync_s\": %.3f, \"total_s\": %.3f, \"GB_s\": %.3f, "
           "\"bad\": %ld, \"rdcc\": \"%s\", \"check\": %s}\n",
           mode, (unsigned long long)dims[0], (unsigned long long)dims[1], (unsigned long long)cdims[0],
           (unsigned long long)cdims[1], t1 - t0, t2 - t1, t3 - t2, t3 - t0, bytes / (t3 - t0) / 1e9, bad, rdcc,
           (e >= 0 && bad == 0) ? "true" : "false");
    return (e >= 0 && bad == 0) ? 0 : 1;
}
