#!/usr/bin/env python3
"""patch_vfd_write_selection.py — E18: write-side mirror of the threaded read_selection (local prototype).

Adds H5FD__gds_write_selection to hpc-io vfd-gds (on top of patch_vfd_read_selection_mt.py): per selection with a
device source, one cuFileWrite straight from the source when file and memory selections are each one contiguous
sequence; when only the file selection is one contiguous range (a whole chunk), the strided source rows are gathered
into a per-worker registered device scratch buffer with cudaMemcpy2D and written with one cuFileWrite. File selections
with gaps, host sources and ranges over 256 MiB use HDF5's H5FDwrite_from_selection (previous behaviour), so no
unselected file bytes are ever overwritten. Jobs run on H5FD_GDS_SEL_THREADS workers (default 8).

Usage: patch_vfd_write_selection.py VFD_SRC_DIR
"""
import subprocess, sys
from pathlib import Path

src = Path(sys.argv[1])
here = Path(__file__).resolve().parent
subprocess.run([sys.executable, str(here / "patch_vfd_read_selection_mt.py"), str(src)], check=True)
p = src / "src/H5FDgds.c"
t = p.read_text()


def sub(old, new, what):
    global t
    if t.count(old) != 1:
        sys.exit(f"anchor for {what} found {t.count(old)} times")
    t = t.replace(old, new)


sub("""    gds_run_t     *runs;      /* scratch path: copy runs (src offsets relative to the scratch start) */
    size_t         nruns;
} gds_job_t;""", """    gds_run_t     *runs;      /* scratch path: copy runs (src offsets relative to the scratch start) */
    size_t         nruns;
    int            is_write;  /* E18: gather runs into scratch, then cuFileWrite */
} gds_job_t;""", "job struct")

# worker: handle write jobs
sub("""        if (jb->direct_off != (size_t)-1) {
            ssize_t r = cuFileRead(file->cf_handle, jb->dst, jb->nbytes, jb->file_off, (off_t)jb->direct_off);
            if (r < 0 || (size_t)r != jb->nbytes) w->err = 1;
            continue;
        }""", """        if (jb->direct_off != (size_t)-1) {
            ssize_t r = jb->is_write
                            ? cuFileWrite(file->cf_handle, jb->dst, jb->nbytes, jb->file_off, (off_t)jb->direct_off)
                            : cuFileRead(file->cf_handle, jb->dst, jb->nbytes, jb->file_off, (off_t)jb->direct_off);
            if (r < 0 || (size_t)r != jb->nbytes) w->err = 1;
            continue;
        }""", "worker direct")
sub("""        unsigned char *scr = (unsigned char *)file->sel_tscratch[w->slot];
        ssize_t r = cuFileRead(file->cf_handle, scr, jb->nbytes, jb->file_off, 0);""", """        unsigned char *scr = (unsigned char *)file->sel_tscratch[w->slot];
        if (jb->is_write) {
            /* gather the strided source rows into scratch, then one write of the contiguous file range */
            for (size_t k = 0; k < jb->nruns; k++) {
                gds_run_t run = jb->runs[k];
                run.dst = scr; run.src = jb->dst;
                if (gds_run_flush(&run) < 0) { w->err = 4; break; }
            }
            if (w->err) break;
            ssize_t r = cuFileWrite(file->cf_handle, scr, jb->nbytes, jb->file_off, 0);
            if (r < 0 || (size_t)r != jb->nbytes) { w->err = 5; break; }
            continue;
        }
        ssize_t r = cuFileRead(file->cf_handle, scr, jb->nbytes, jb->file_off, 0);""", "worker scratch")

# factor phase 2 into a helper so the write path can reuse it
sub("""    /* phase 2: run the jobs on worker threads */
    if (njobs > 0) {""", """    /* phase 2: run the jobs on worker threads */
    if (njobs > 0 && gds_run_jobs(file, jobs, njobs) < 0)
        H5FD_GDS_GOTO_ERROR(H5E_IO, H5E_READERROR, FAIL, "read_selection worker failed");
    if (0) {""", "phase 2")

HELPER = r'''
static int
gds_run_jobs(H5FD_gds_t *file, gds_job_t *jobs, size_t njobs)
{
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
        if (w[k].err) return -1;
    return 0;
}

static herr_t
H5FD__gds_write_selection(H5FD_t *_file, H5FD_mem_t type, hid_t dxpl_id, size_t count, hid_t mem_spaces[],
                          hid_t file_spaces[], haddr_t offsets[], size_t element_sizes[], const void *bufs[])
{
    H5FD_gds_t *file      = (H5FD_gds_t *)_file;
    herr_t      ret_value = SUCCEED;
    gds_seqs_t  fs = {0}, ms = {0};
    size_t      esize = 0;
    const void *buf   = NULL;
    hbool_t     sizes_done = FALSE, bufs_done = FALSE;
    gds_job_t  *jobs = NULL;
    size_t      njobs = 0;

    if (count > 0 && NULL == (jobs = calloc(count, sizeof(gds_job_t))))
        H5FD_GDS_GOTO_ERROR(H5E_RESOURCE, H5E_CANTALLOC, FAIL, "can't allocate jobs");
    for (size_t i = 0; i < count; i++) {
        if (!sizes_done) {
            if (element_sizes[i] == 0) { sizes_done = TRUE; } else esize = element_sizes[i];
        }
        if (!bufs_done) {
            if (bufs[i] == NULL) { bufs_done = TRUE; } else buf = bufs[i];
        }
        hid_t       msp = mem_spaces[i], fsp = file_spaces[i];
        haddr_t     base = offsets[i];
        size_t      es = esize;
        const void *b = buf;
        hbool_t     fallback = !is_device_pointer(b);
        if (!fallback) {
            if (gds_seqs_get(fsp, es, &fs) < 0 || gds_seqs_get(msp, es, &ms) < 0)
                H5FD_GDS_GOTO_ERROR(H5E_DATASPACE, H5E_CANTGET, FAIL, "can't get selection sequences");
            if (fs.n == 0)
                continue;
            gds_job_t *jb = &jobs[njobs];
            jb->is_write = 1;
            jb->dst = (unsigned char *)b; /* source, for writes */
            jb->file_off = (off_t)(base + fs.off[0]);
            if (fs.n == 1 && ms.n == 1) {
                jb->nbytes = fs.len[0]; jb->direct_off = ms.off[0];
                njobs++;
                continue;
            }
            if (fs.n != 1 || fs.len[0] > ((size_t)256 << 20))
                fallback = TRUE; /* gaps in the file range (or too large): never write unselected bytes */
            else {
                size_t lo = fs.off[0];
                jb->nbytes = fs.len[0]; jb->direct_off = (size_t)-1;
                size_t cap = 0; gds_run_t run = {0};
                size_t fi = 0, mi = 0, fdone = 0, mdone = 0;
                while (fi < fs.n && mi < ms.n) {
                    size_t flen = fs.len[fi] - fdone, mlen = ms.len[mi] - mdone;
                    size_t n = flen < mlen ? flen : mlen;
                    /* gather: dst = scratch at the file-relative offset, src = user buffer at the memory offset */
                    if (gds_job_add_piece(jb, &cap, &run, fs.off[fi] + fdone - lo, ms.off[mi] + mdone, n) < 0)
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
            if (H5FDwrite_from_selection(_file, type, dxpl_id, 1, &msp, &fsp, &base, &es, &b) < 0)
                H5FD_GDS_GOTO_ERROR(H5E_VFL, H5E_WRITEERROR, FAIL, "write_from_selection failed");
        }
    }
    if (njobs > 0 && gds_run_jobs(file, jobs, njobs) < 0)
        H5FD_GDS_GOTO_ERROR(H5E_IO, H5E_WRITEERROR, FAIL, "write_selection worker failed");
    /* writes may extend the file */
    for (size_t j = 0; j < njobs; j++) {
        haddr_t end = (haddr_t)jobs[j].file_off + jobs[j].nbytes;
        if (end > file->eof) file->eof = end;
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
# insert helper + write_selection right before H5FD__gds_read_selection definition
anchor = "static herr_t\nH5FD__gds_read_selection(H5FD_t *_file, H5FD_mem_t type, hid_t dxpl_id, size_t count, hid_t mem_spaces[],"
if t.count(anchor) != 1:
    sys.exit("read_selection anchor")
t = t.replace(anchor, HELPER + "\n" + anchor)
sub("""static herr_t  H5FD__gds_read_selection(H5FD_t *_file, H5FD_mem_t type, hid_t dxpl_id, size_t count,
                                        hid_t mem_spaces[], hid_t file_spaces[], haddr_t offsets[],
                                        size_t element_sizes[], void *bufs[]);
""", """static herr_t  H5FD__gds_read_selection(H5FD_t *_file, H5FD_mem_t type, hid_t dxpl_id, size_t count,
                                        hid_t mem_spaces[], hid_t file_spaces[], haddr_t offsets[],
                                        size_t element_sizes[], void *bufs[]);
static herr_t  H5FD__gds_write_selection(H5FD_t *_file, H5FD_mem_t type, hid_t dxpl_id, size_t count,
                                         hid_t mem_spaces[], hid_t file_spaces[], haddr_t offsets[],
                                         size_t element_sizes[], const void *bufs[]);
""", "prototype")
sub("""    NULL,                    /* write_selection      */""",
    """    H5FD__gds_write_selection, /* write_selection    */""", "class table")
p.write_text(t)
print("patched write_selection", p)
