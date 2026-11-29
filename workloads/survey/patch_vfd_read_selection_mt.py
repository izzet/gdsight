#!/usr/bin/env python3
"""patch_vfd_read_selection_mt.py — E17: the read_selection fix of patch_vfd_read_selection.py, with the per-chunk
work run concurrently (local prototype).

HDF5 passes all chunks of an H5Dread in one read_selection call. The main thread now builds a job per selection
(HDF5 dataspace calls are not thread-safe): direct read, or scratch read of the bounding range plus a list of
cudaMemcpy2D runs; host-destination / oversized selections still go through H5FDread_from_selection on the main
thread. Then H5FD_GDS_SEL_THREADS worker threads (default 8) execute the jobs, each with its own registered device
scratch buffer (kept per file and thread slot).

Usage: patch_vfd_read_selection_mt.py VFD_SRC_DIR  (applies patch_vfd_read_selection.py first, then rewrites it)
"""
import subprocess, sys
from pathlib import Path

src = Path(sys.argv[1])
here = Path(__file__).resolve().parent
subprocess.run([sys.executable, str(here / "patch_vfd_read_selection.py"), str(src)], check=True)
p = src / "src/H5FDgds.c"
t = p.read_text()


def sub(old, new, what):
    global t
    if t.count(old) != 1:
        sys.exit(f"anchor for {what} found {t.count(old)} times")
    t = t.replace(old, new)


sub("""    void          *sel_scratch;    /* read_selection: registered device scratch buffer (prototype) */
    size_t         sel_scratch_size;
""", """    void          *sel_scratch;    /* read_selection: registered device scratch buffer (prototype) */
    size_t         sel_scratch_size;
    void          *sel_tscratch[64];      /* per worker-thread scratch (E17) */
    size_t         sel_tscratch_size[64];
""", "struct fields")

sub("""    if (file->sel_scratch) {
        cuFileBufDeregister(file->sel_scratch);
        cudaFree(file->sel_scratch);
        file->sel_scratch = NULL;
    }
""", """    if (file->sel_scratch) {
        cuFileBufDeregister(file->sel_scratch);
        cudaFree(file->sel_scratch);
        file->sel_scratch = NULL;
    }
    for (int k = 0; k < 64; k++)
        if (file->sel_tscratch[k]) {
            cuFileBufDeregister(file->sel_tscratch[k]);
            cudaFree(file->sel_tscratch[k]);
            file->sel_tscratch[k] = NULL;
        }
""", "close")

# Replace the body of H5FD__gds_read_selection with the job-based version.
start = t.index("static herr_t\nH5FD__gds_read_selection(H5FD_t *_file, H5FD_mem_t type, hid_t dxpl_id, size_t count, hid_t mem_spaces[],")
end = t.index("    H5FD_GDS_FUNC_LEAVE_API;\n}\n", start) + len("    H5FD_GDS_FUNC_LEAVE_API;\n}\n")

NEW = r'''/* E17: one unit of read_selection work, built on the main thread, run by a worker. */
typedef struct {
    off_t          file_off;  /* absolute file offset of the bounding range */
    size_t         nbytes;    /* bytes to read */
    unsigned char *dst;       /* destination buffer base */
    size_t         direct_off; /* direct: offset in dst; (size_t)-1 means scratch path */
    gds_run_t     *runs;      /* scratch path: copy runs (src offsets relative to the scratch start) */
    size_t         nruns;
} gds_job_t;

typedef struct {
    H5FD_gds_t *file;
    gds_job_t  *jobs;
    size_t      njobs;
    int         slot, nslots, device;
    int         err;
} gds_worker_t;

static void *
gds_worker(void *arg)
{
    gds_worker_t *w = (gds_worker_t *)arg;
    H5FD_gds_t   *file = w->file;
    cudaSetDevice(w->device);
    for (size_t j = (size_t)w->slot; j < w->njobs && !w->err; j += (size_t)w->nslots) {
        gds_job_t *jb = &w->jobs[j];
        if (jb->direct_off != (size_t)-1) {
            ssize_t r = cuFileRead(file->cf_handle, jb->dst, jb->nbytes, jb->file_off, (off_t)jb->direct_off);
            if (r < 0 || (size_t)r != jb->nbytes) w->err = 1;
            continue;
        }
        if (file->sel_tscratch_size[w->slot] < jb->nbytes) {
            if (file->sel_tscratch[w->slot]) {
                cuFileBufDeregister(file->sel_tscratch[w->slot]);
                cudaFree(file->sel_tscratch[w->slot]);
                file->sel_tscratch[w->slot] = NULL;
            }
            size_t sz = (jb->nbytes + 0xFFFFF) & ~(size_t)0xFFFFF;
            if (cudaMalloc(&file->sel_tscratch[w->slot], sz) != cudaSuccess) { w->err = 2; break; }
            cuFileBufRegister(file->sel_tscratch[w->slot], sz, 0);
            file->sel_tscratch_size[w->slot] = sz;
        }
        unsigned char *scr = (unsigned char *)file->sel_tscratch[w->slot];
        ssize_t r = cuFileRead(file->cf_handle, scr, jb->nbytes, jb->file_off, 0);
        if (r < 0 || (size_t)r != jb->nbytes) { w->err = 3; break; }
        for (size_t k = 0; k < jb->nruns; k++) {
            gds_run_t run = jb->runs[k];
            run.dst = jb->dst; run.src = scr;
            if (gds_run_flush(&run) < 0) { w->err = 4; break; }
        }
    }
    return NULL;
}

/* append the current run (if any) to a job's run list */
static int
gds_job_push_run(gds_job_t *jb, size_t *cap, gds_run_t *r)
{
    if (r->nrows == 0) return 0;
    if (jb->nruns == *cap) {
        size_t nc = *cap ? 2 * *cap : 4;
        gds_run_t *nr = realloc(jb->runs, nc * sizeof(gds_run_t));
        if (!nr) return -1;
        jb->runs = nr; *cap = nc;
    }
    jb->runs[jb->nruns++] = *r;
    r->nrows = 0;
    return 0;
}

/* like gds_run_add, but finished runs are appended to the job instead of executed */
static int
gds_job_add_piece(gds_job_t *jb, size_t *cap, gds_run_t *r, size_t dst_off, size_t src_off, size_t len)
{
    if (r->nrows > 0 && len == r->len) {
        size_t last_dst = r->dst_off + (r->nrows - 1) * r->dpitch;
        size_t last_src = r->src_off + (r->nrows - 1) * r->spitch;
        if (r->nrows == 1 && dst_off >= last_dst + len && src_off >= last_src + len) {
            r->dpitch = dst_off - last_dst; r->spitch = src_off - last_src; r->nrows = 2;
            return 0;
        }
        if (r->nrows > 1 && dst_off == last_dst + r->dpitch && src_off == last_src + r->spitch) {
            r->nrows++;
            return 0;
        }
    }
    if (gds_job_push_run(jb, cap, r) < 0) return -1;
    r->nrows = 1; r->len = len; r->dst_off = dst_off; r->src_off = src_off; r->dpitch = r->spitch = 0;
    return 0;
}

static herr_t
H5FD__gds_read_selection(H5FD_t *_file, H5FD_mem_t type, hid_t dxpl_id, size_t count, hid_t mem_spaces[],
                         hid_t file_spaces[], haddr_t offsets[], size_t element_sizes[], void *bufs[])
{
    H5FD_gds_t *file      = (H5FD_gds_t *)_file;
    herr_t      ret_value = SUCCEED;
    gds_seqs_t  fs = {0}, ms = {0};
    size_t      esize = 0;
    void       *buf   = NULL;
    hbool_t     sizes_done = FALSE, bufs_done = FALSE;
    gds_job_t  *jobs = NULL;
    size_t      njobs = 0;

    if (count > 0 && NULL == (jobs = calloc(count, sizeof(gds_job_t))))
        H5FD_GDS_GOTO_ERROR(H5E_RESOURCE, H5E_CANTALLOC, FAIL, "can't allocate jobs");

    /* phase 1 (main thread): plan every selection; host / oversized ones are done here directly */
    for (size_t i = 0; i < count; i++) {
        if (!sizes_done) {
            if (element_sizes[i] == 0) { sizes_done = TRUE; } else esize = element_sizes[i];
        }
        if (!bufs_done) {
            if (bufs[i] == NULL) { bufs_done = TRUE; } else buf = bufs[i];
        }
        hid_t   msp = mem_spaces[i], fsp = file_spaces[i];
        haddr_t base = offsets[i];
        size_t  es = esize;
        void   *b = buf;
        hbool_t fallback = !is_device_pointer(b);
        if (!fallback) {
            if (gds_seqs_get(fsp, es, &fs) < 0 || gds_seqs_get(msp, es, &ms) < 0)
                H5FD_GDS_GOTO_ERROR(H5E_DATASPACE, H5E_CANTGET, FAIL, "can't get selection sequences");
            if (fs.n == 0)
                continue;
            size_t lo = fs.off[0], hi = fs.off[fs.n - 1] + fs.len[fs.n - 1], sel = 0;
            for (size_t k = 0; k < fs.n; k++) sel += fs.len[k];
            gds_job_t *jb = &jobs[njobs];
            jb->dst = (unsigned char *)b;
            jb->file_off = (off_t)(base + lo);
            if (fs.n == 1 && ms.n == 1) {
                jb->nbytes = fs.len[0]; jb->direct_off = ms.off[0];
                njobs++;
                continue;
            }
            if (hi - lo > 4 * sel + (1u << 20) || hi - lo > ((size_t)256 << 20))
                fallback = TRUE;
            else {
                jb->nbytes = hi - lo; jb->direct_off = (size_t)-1;
                size_t cap = 0; gds_run_t run = {0};
                size_t fi = 0, mi = 0, fdone = 0, mdone = 0;
                while (fi < fs.n && mi < ms.n) {
                    size_t flen = fs.len[fi] - fdone, mlen = ms.len[mi] - mdone;
                    size_t n = flen < mlen ? flen : mlen;
                    if (gds_job_add_piece(jb, &cap, &run, ms.off[mi] + mdone, fs.off[fi] + fdone - lo, n) < 0)
                        H5FD_GDS_GOTO_ERROR(H5E_RESOURCE, H5E_CANTALLOC, FAIL, "can't build copy runs");
                    fdone += n; mdone += n;
                    if (fdone == fs.len[fi]) { fi++; fdone = 0; }
                    if (mdone == ms.len[mi]) { mi++; mdone = 0; }
                }
                if (gds_job_push_run(jb, &cap, &run) < 0)
                    H5FD_GDS_GOTO_ERROR(H5E_RESOURCE, H5E_CANTALLOC, FAIL, "can't build copy runs");
                njobs++;
                continue;
            }
        }
        if (fallback) {
            if (H5FDread_from_selection(_file, type, dxpl_id, 1, &msp, &fsp, &base, &es, &b) < 0)
                H5FD_GDS_GOTO_ERROR(H5E_VFL, H5E_READERROR, FAIL, "read_from_selection failed");
        }
    }

    /* phase 2: run the jobs on worker threads */
    if (njobs > 0) {
        int nt = 8;
        const char *e = getenv("H5FD_GDS_SEL_THREADS");
        if (e && atoi(e) > 0) nt = atoi(e);
        if (nt > 64) nt = 64;
        if ((size_t)nt > njobs) nt = (int)njobs;
        int dev = 0;
        cudaGetDevice(&dev);
        gds_worker_t w[64];
        pthread_t    th[64];
        for (int k = 0; k < nt; k++) {
            w[k].file = file; w[k].jobs = jobs; w[k].njobs = njobs; w[k].slot = k; w[k].nslots = nt;
            w[k].device = dev; w[k].err = 0;
        }
        if (nt == 1)
            gds_worker(&w[0]);
        else {
            for (int k = 0; k < nt; k++) pthread_create(&th[k], NULL, gds_worker, &w[k]);
            for (int k = 0; k < nt; k++) pthread_join(th[k], NULL);
        }
        for (int k = 0; k < nt; k++)
            if (w[k].err)
                H5FD_GDS_GOTO_ERROR(H5E_IO, H5E_READERROR, FAIL, "read_selection worker failed");
    }

done:
    if (jobs) {
        for (size_t j = 0; j < njobs; j++) free(jobs[j].runs);
        free(jobs);
    }
    gds_seqs_free(&fs);
    gds_seqs_free(&ms);
    H5FD_GDS_FUNC_LEAVE_API;
}
'''
t = t[:start] + NEW + t[end:]
p.write_text(t)
print("patched read_selection (multi-threaded)", p)
