#!/usr/bin/env python3
"""patch_vfd_read_selection.py — local VFD-only fix for F5's chunk-cache-off path (survey use; not submitted).

With the chunk cache off (or chunks larger than it) and a driver that implements `read_selection`, HDF5 2.x hands
the driver one (file selection, memory selection) pair per chunk instead of one small read per chunk row. hpc-io
vfd-gds 1.0.3 has no `read_selection`, so HDF5 falls back to per-row driver reads (one sub-4 KiB cuFileRead per row,
F5). This adds `H5FD__gds_read_selection`:
  - device destination, one contiguous sequence in file and memory: one cuFileRead straight into the destination;
  - device destination, strided: one cuFileRead of the selection's bounding file range into a registered device
    scratch buffer kept per file, then the pieces copied device-to-device, merged into cudaMemcpy2D runs (same run
    detection as patch_h5_memcopy2d.py);
  - host destination, or a bounding range much larger than the selection: HDF5's own H5FDread_from_selection
    (per-sequence reads, the previous behaviour).
Also applies the pointer-classification fix of patch_h5_memcopy2d.py (`--vfd-ptr-only` part). Writes unchanged.

Usage: patch_vfd_read_selection.py VFD_SRC_DIR   (vfd-gds-hpcio-1.0.3 tree, edited in place; stock HDF5 2.3.0)
"""
import subprocess, sys
from pathlib import Path

src = Path(sys.argv[1])
here = Path(__file__).resolve().parent
subprocess.run([sys.executable, str(here / "patch_h5_memcopy2d.py"), "vfd", str(src), "--vfd-ptr-only"], check=True)
p = src / "src/H5FDgds.c"
t = p.read_text()


def sub(old, new, what):
    global t
    if t.count(old) != 1:
        sys.exit(f"anchor for {what} found {t.count(old)} times")
    t = t.replace(old, new)


sub("""    CUfileHandle_t cf_handle;      /* cufile handle */
""", """    CUfileHandle_t cf_handle;      /* cufile handle */
    void          *sel_scratch;    /* read_selection: registered device scratch buffer (prototype) */
    size_t         sel_scratch_size;
""", "struct fields")

sub("""    /* close file handle */
    cuFileHandleDeregister(file->cf_handle);
""", """    /* close file handle */
    cuFileHandleDeregister(file->cf_handle);
    if (file->sel_scratch) {
        cuFileBufDeregister(file->sel_scratch);
        cudaFree(file->sel_scratch);
        file->sel_scratch = NULL;
    }
""", "close")

sub("""static herr_t  H5FD__gds_ctl(H5FD_t *_file, uint64_t op_code, uint64_t flags, const void *input,
                              void **output);
""", """static herr_t  H5FD__gds_ctl(H5FD_t *_file, uint64_t op_code, uint64_t flags, const void *input,
                              void **output);
static herr_t  H5FD__gds_read_selection(H5FD_t *_file, H5FD_mem_t type, hid_t dxpl_id, size_t count,
                                        hid_t mem_spaces[], hid_t file_spaces[], haddr_t offsets[],
                                        size_t element_sizes[], void *bufs[]);
""", "prototype")

sub("""    NULL,                    /* read_selection       */""",
    """    H5FD__gds_read_selection, /* read_selection      */""", "class table")

FUNC = r'''
/* ---- read_selection (prototype, see patch_vfd_read_selection.py) ---- */
typedef struct {
    size_t   n, cap;
    hsize_t *off;
    size_t  *len;
} gds_seqs_t;

static void
gds_seqs_free(gds_seqs_t *s)
{
    free(s->off);
    free(s->len);
    s->off = NULL; s->len = NULL; s->n = s->cap = 0;
}

/* All sequences (byte offset/length, iteration order) of a selection. Returns <0 on error. */
static int
gds_seqs_get(hid_t space, size_t esize, gds_seqs_t *s)
{
    hid_t iter = H5Ssel_iter_create(space, esize, 0);
    if (iter < 0)
        return -1;
    s->n = 0;
    for (;;) {
        if (s->cap - s->n < 1024) {
            size_t nc = s->cap ? 2 * s->cap : 4096;
            hsize_t *no = realloc(s->off, nc * sizeof(hsize_t));
            if (!no) { H5Ssel_iter_close(iter); return -1; }
            s->off = no;
            size_t *nl = realloc(s->len, nc * sizeof(size_t));
            if (!nl) { H5Ssel_iter_close(iter); return -1; }
            s->len = nl;
            s->cap = nc;
        }
        size_t nseq = 0, nelem = 0;
        if (H5Ssel_iter_get_seq_list(iter, s->cap - s->n, (size_t)-1, &nseq, &nelem, s->off + s->n, s->len + s->n) < 0) {
            H5Ssel_iter_close(iter);
            return -1;
        }
        if (nseq == 0)
            break;
        s->n += nseq;
    }
    H5Ssel_iter_close(iter);
    return 0;
}

typedef struct {
    unsigned char       *dst;
    const unsigned char *src;
    size_t               nrows, len;
    size_t               dst_off, src_off, dpitch, spitch;
} gds_run_t;

static int
gds_run_flush(gds_run_t *r)
{
    cudaError_t e = cudaSuccess;
    if (r->nrows == 1)
        e = cudaMemcpy(r->dst + r->dst_off, r->src + r->src_off, r->len, cudaMemcpyDefault);
    else if (r->nrows > 1)
        e = cudaMemcpy2D(r->dst + r->dst_off, r->dpitch, r->src + r->src_off, r->spitch, r->len, r->nrows,
                         cudaMemcpyDefault);
    r->nrows = 0;
    return e == cudaSuccess ? 0 : -1;
}

/* add piece (dst_off <- src_off, len) to the run, flushing when it does not continue it */
static int
gds_run_add(gds_run_t *r, size_t dst_off, size_t src_off, size_t len)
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
    if (gds_run_flush(r) < 0)
        return -1;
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

    for (size_t i = 0; i < count; i++) {
        /* HDF5 convention: a 0 element size / NULL buffer means "same as the previous one from here on" */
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
            if (fs.n == 1 && ms.n == 1) {
                /* contiguous in both: read straight into the destination */
                ssize_t r = cuFileRead(file->cf_handle, b, fs.len[0], (off_t)(base + fs.off[0]), (off_t)ms.off[0]);
                if (r < 0 || (size_t)r != fs.len[0])
                    H5FD_GDS_GOTO_ERROR(H5E_IO, H5E_READERROR, FAIL, "cuFileRead failed in read_selection");
                continue;
            }
            if (hi - lo > 4 * sel + (1u << 20) || hi - lo > ((size_t)256 << 20))
                fallback = TRUE; /* bounding range too large for the scratch path */
            else {
                if (file->sel_scratch_size < hi - lo) {
                    if (file->sel_scratch) {
                        cuFileBufDeregister(file->sel_scratch);
                        cudaFree(file->sel_scratch);
                        file->sel_scratch = NULL;
                    }
                    size_t sz = (hi - lo + 0xFFFFF) & ~(size_t)0xFFFFF;
                    if (cudaMalloc(&file->sel_scratch, sz) != cudaSuccess)
                        H5FD_GDS_GOTO_ERROR(H5E_RESOURCE, H5E_CANTALLOC, FAIL, "can't allocate scratch");
                    cuFileBufRegister(file->sel_scratch, sz, 0); /* optional; unregistered also works */
                    file->sel_scratch_size = sz;
                }
                ssize_t r = cuFileRead(file->cf_handle, file->sel_scratch, hi - lo, (off_t)(base + lo), 0);
                if (r < 0 || (size_t)r != hi - lo)
                    H5FD_GDS_GOTO_ERROR(H5E_IO, H5E_READERROR, FAIL, "cuFileRead failed in read_selection");
                /* walk file and memory sequences in lockstep (as H5VM_opvv) */
                gds_run_t run = {0};
                run.dst = (unsigned char *)b; run.src = (const unsigned char *)file->sel_scratch;
                size_t fi = 0, mi = 0, fdone = 0, mdone = 0;
                while (fi < fs.n && mi < ms.n) {
                    size_t flen = fs.len[fi] - fdone, mlen = ms.len[mi] - mdone;
                    size_t n = flen < mlen ? flen : mlen;
                    if (gds_run_add(&run, ms.off[mi] + mdone, fs.off[fi] + fdone - lo, n) < 0)
                        H5FD_GDS_GOTO_ERROR(H5E_IO, H5E_READERROR, FAIL, "device copy failed");
                    fdone += n; mdone += n;
                    if (fdone == fs.len[fi]) { fi++; fdone = 0; }
                    if (mdone == ms.len[mi]) { mi++; mdone = 0; }
                }
                if (gds_run_flush(&run) < 0)
                    H5FD_GDS_GOTO_ERROR(H5E_IO, H5E_READERROR, FAIL, "device copy failed");
                continue;
            }
        }
        if (fallback) {
            if (H5FDread_from_selection(_file, type, dxpl_id, 1, &msp, &fsp, &base, &es, &b) < 0)
                H5FD_GDS_GOTO_ERROR(H5E_VFL, H5E_READERROR, FAIL, "read_from_selection failed");
        }
    }

done:
    gds_seqs_free(&fs);
    gds_seqs_free(&ms);
    H5FD_GDS_FUNC_LEAVE_API;
}
'''
# append the function before the ctl function definition
anchor = "/*-------------------------------------------------------------------------\n * Function:    H5FD__gds_ctl"
if t.count(anchor) != 1:
    # fall back: append at end of file
    t += FUNC
else:
    t = t.replace(anchor, FUNC + "\n" + anchor)
p.write_text(t)
print("patched read_selection", p)
