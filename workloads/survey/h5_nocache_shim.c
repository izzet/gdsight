// h5_nocache_shim.c — LD_PRELOAD shim: open every HDF5 dataset with the raw-data chunk cache disabled.
//
// Interposes H5Dopen2. When the caller passes H5P_DEFAULT as the dataset access property list, the shim opens the
// dataset with a new access list whose chunk cache is 0 bytes (H5Pset_chunk_cache(dapl, 0, 0, 1.0)). Used to test
// whether an application that cannot set the cache itself (Legate's HDF5 reader) behaves differently without it.
// The HDF5 calls resolve to whatever libhdf5 the process loaded (Legate bundles a renamed copy).
// Build: gcc -shared -fPIC -O2 -o libh5_nocache_shim.so h5_nocache_shim.c -ldl
#define _GNU_SOURCE
#include <dlfcn.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>

typedef int64_t hid_t;
typedef int herr_t;
#define H5P_DEFAULT_ID ((hid_t)0)

typedef hid_t (*dopen_t)(hid_t, const char *, hid_t);
typedef hid_t (*pcreate_t)(hid_t);
typedef herr_t (*pset_cc_t)(hid_t, size_t, size_t, double);
typedef herr_t (*pclose_t)(hid_t);
typedef herr_t (*h5open_t)(void);

static unsigned long n_opens;

hid_t H5Dopen2(hid_t loc_id, const char *name, hid_t dapl_id)
{
    static dopen_t real;
    static pcreate_t pcreate;
    static pset_cc_t pset;
    static pclose_t pclose;
    static hid_t *dapl_cls;
    if (!real) {
        real    = (dopen_t)dlsym(RTLD_NEXT, "H5Dopen2");
        pcreate = (pcreate_t)dlsym(RTLD_NEXT, "H5Pcreate");
        pset    = (pset_cc_t)dlsym(RTLD_NEXT, "H5Pset_chunk_cache");
        pclose  = (pclose_t)dlsym(RTLD_NEXT, "H5Pclose");
        dapl_cls = (hid_t *)dlsym(RTLD_NEXT, "H5P_CLS_DATASET_ACCESS_ID_g");
        h5open_t h5open = (h5open_t)dlsym(RTLD_NEXT, "H5open");
        if (h5open) h5open();
    }
    if (dapl_id != H5P_DEFAULT_ID || !pcreate || !pset || !dapl_cls)
        return real(loc_id, name, dapl_id);
    hid_t dapl = pcreate(*dapl_cls);
    if (dapl < 0 || pset(dapl, 0, 0, 1.0) < 0)
        return real(loc_id, name, dapl_id);
    hid_t d = real(loc_id, name, dapl);
    pclose(dapl);
    if (getenv("H5_NOCACHE_SHIM_VERBOSE")) fprintf(stderr, "h5_nocache_shim: opened %s with a 0-byte chunk cache\n", name);
    n_opens++;
    return d;
}
