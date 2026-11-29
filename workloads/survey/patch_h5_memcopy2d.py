#!/usr/bin/env python3
"""patch_h5_memcopy2d.py — prototype fix for F5 (local only, not for upstream submission without review).

HDF5 side (H5Dcompact.c, H5FDpublic.h): when the file driver sets the new feature bit H5FD_FEAT_MEMMANAGE_2D,
H5D__compact_readvv/_writevv merge consecutive memory-copy sequences that have the same length and constant
source and destination strides into one H5FD_CTL_MEM_COPY_2D request (an experimental opcode), instead of one
H5FD_CTL_MEM_COPY per sequence. Cached chunks go through this path, so a 256 x 256 float chunk of a wider
dataset becomes one request instead of 256.

VFD side (hpc-io vfd-gds H5FDgds.c): sets H5FD_FEAT_MEMMANAGE_2D, serves H5FD_CTL_MEM_COPY_2D with one
cudaMemcpy2D, and classifies pointers by cudaPointerAttributes.type instead of devicePointer != NULL (under HMM
every host pointer has a devicePointer); host-to-host copies use memcpy instead of cudaMemcpy.

Each part can be applied alone: --vfd-ptr-only patches only the pointer classification / memcpy part of the VFD.

Usage: patch_h5_memcopy2d.py hdf5 SRC_DIR      (hdf5-2.3.0 source tree, edited in place)
       patch_h5_memcopy2d.py vfd SRC_DIR [--vfd-ptr-only]   (vfd-gds-hpcio-1.0.3 source tree, edited in place)
"""
import sys
from pathlib import Path


def sub(text, old, new, what):
    if text.count(old) != 1:
        sys.exit(f"patch anchor for {what} found {text.count(old)} times")
    return text.replace(old, new)


PUBLIC_FEAT = """#define H5FD_FEAT_READWRITE_NO_H5_CALLS 0x00020000
"""
PUBLIC_FEAT_NEW = PUBLIC_FEAT + """
/**
 * (Experimental, local prototype) Defining H5FD_FEAT_MEMMANAGE_2D for a VFL driver that also defines
 * H5FD_FEAT_MEMMANAGE means the driver accepts H5FD_CTL_MEM_COPY_2D requests (H5FD_ctl_memcpy2d_args_t).
 */
#define H5FD_FEAT_MEMMANAGE_2D 0x00040000
"""
PUBLIC_OPC = """#define H5FD_CTL_GET_MPI_FILE_SYNC_OPCODE    8
"""
PUBLIC_OPC_NEW = PUBLIC_OPC + """/* (Experimental, local prototype) strided memory copy; see H5FD_FEAT_MEMMANAGE_2D */
#define H5FD_CTL_MEM_COPY_2D (H5FD_CTL_OPC_EXPER_MIN + 7)
"""
PUBLIC_ARGS = """} H5FD_ctl_memcpy_args_t;
//! <!-- [H5FD_ctl_memcpy_args_t_snip] -->
"""
PUBLIC_ARGS_NEW = PUBLIC_ARGS + """
/** (Experimental) Arguments for H5FD_CTL_MEM_COPY_2D: copy HEIGHT rows of WIDTH bytes; row i goes from
 *  srcbuf + src_off + i * spitch to dstbuf + dst_off + i * dpitch (same layout as cudaMemcpy2D). */
typedef struct H5FD_ctl_memcpy2d_args_t {
    void       *dstbuf;
    hsize_t     dst_off;
    hsize_t     dpitch;
    const void *srcbuf;
    hsize_t     src_off;
    hsize_t     spitch;
    size_t      width;
    size_t      height;
} H5FD_ctl_memcpy2d_args_t;
"""

UD_OLD = """typedef struct H5D_compact_iovv_memmanage_ud_t {
    H5F_shared_t *f_sh;   /* Shared file for dataset */
    void         *dstbuf; /* Pointer to buffer to be read into/written into */
    const void   *srcbuf; /* Pointer to buffer to be read from/written from */
} H5D_compact_iovv_memmanage_ud_t;
"""
UD_NEW = """typedef struct H5D_compact_iovv_memmanage_ud_t {
    H5F_shared_t *f_sh;   /* Shared file for dataset */
    void         *dstbuf; /* Pointer to buffer to be read into/written into */
    const void   *srcbuf; /* Pointer to buffer to be read from/written from */
    /* Pending strided run (prototype): rows of len bytes at dst_off + i * dpitch <- src_off + i * spitch */
    bool    strided; /* Driver accepts H5FD_CTL_MEM_COPY_2D */
    size_t  nrows;   /* Rows in the pending run (0 = none) */
    size_t  len;
    hsize_t dst_off, src_off, dpitch, spitch;
} H5D_compact_iovv_memmanage_ud_t;
"""
PROTO_OLD = """static herr_t  H5D__compact_iovv_memmanage_cb(hsize_t dst_off, hsize_t src_off, size_t len, void *_udata);
"""
PROTO_NEW = PROTO_OLD + """static herr_t  H5D__compact_iovv_memmanage_flush(H5D_compact_iovv_memmanage_ud_t *udata);
"""

CB_OLD = """static herr_t
H5D__compact_iovv_memmanage_cb(hsize_t dst_off, hsize_t src_off, size_t len, void *_udata)
{
    H5D_compact_iovv_memmanage_ud_t *udata = (H5D_compact_iovv_memmanage_ud_t *)_udata;
    H5FD_ctl_memcpy_args_t           op_args;
    uint64_t                         op_flags;
    H5FD_t                          *file_handle = NULL;
    herr_t                           ret_value   = SUCCEED;

    FUNC_ENTER_PACKAGE

    /* Retrieve pointer to file driver structure for ctl call */
"""
CB_NEW = """static herr_t
H5D__compact_iovv_memmanage_flush(H5D_compact_iovv_memmanage_ud_t *udata)
{
    H5FD_ctl_memcpy_args_t   op_args;
    H5FD_ctl_memcpy2d_args_t op2_args;
    uint64_t                 op_flags;
    H5FD_t                  *file_handle = NULL;
    herr_t                   ret_value   = SUCCEED;

    FUNC_ENTER_PACKAGE

    if (udata->nrows == 0)
        HGOTO_DONE(SUCCEED);

    if (H5F_shared_get_file_driver(udata->f_sh, &file_handle) < 0)
        HGOTO_ERROR(H5E_IO, H5E_CANTGET, FAIL, "can't get file handle");
    op_flags = H5FD_CTL_ROUTE_TO_TERMINAL_VFD_FLAG | H5FD_CTL_FAIL_IF_UNKNOWN_FLAG;

    if (udata->nrows == 1) {
        op_args.dstbuf  = udata->dstbuf;
        op_args.dst_off = udata->dst_off;
        op_args.srcbuf  = udata->srcbuf;
        op_args.src_off = udata->src_off;
        op_args.len     = udata->len;
        if (H5FD_ctl(file_handle, H5FD_CTL_MEM_COPY, op_flags, &op_args, NULL) < 0)
            HGOTO_ERROR(H5E_IO, H5E_FCNTL, FAIL, "VFD memcpy request failed");
    }
    else {
        op2_args.dstbuf  = udata->dstbuf;
        op2_args.dst_off = udata->dst_off;
        op2_args.dpitch  = udata->dpitch;
        op2_args.srcbuf  = udata->srcbuf;
        op2_args.src_off = udata->src_off;
        op2_args.spitch  = udata->spitch;
        op2_args.width   = udata->len;
        op2_args.height  = udata->nrows;
        if (H5FD_ctl(file_handle, H5FD_CTL_MEM_COPY_2D, op_flags, &op2_args, NULL) < 0)
            HGOTO_ERROR(H5E_IO, H5E_FCNTL, FAIL, "VFD 2-D memcpy request failed");
    }
    udata->nrows = 0;

done:
    FUNC_LEAVE_NOAPI(ret_value)
} /* end H5D__compact_iovv_memmanage_flush() */

static herr_t
H5D__compact_iovv_memmanage_cb(hsize_t dst_off, hsize_t src_off, size_t len, void *_udata)
{
    H5D_compact_iovv_memmanage_ud_t *udata = (H5D_compact_iovv_memmanage_ud_t *)_udata;
    H5FD_ctl_memcpy_args_t           op_args;
    uint64_t                         op_flags;
    H5FD_t                          *file_handle = NULL;
    herr_t                           ret_value   = SUCCEED;

    FUNC_ENTER_PACKAGE

    if (udata->strided) {
        /* Extend the pending run if this sequence continues it with the same length and strides */
        if (udata->nrows > 0 && len == udata->len) {
            hsize_t last_dst = udata->dst_off + (udata->nrows - 1) * udata->dpitch;
            hsize_t last_src = udata->src_off + (udata->nrows - 1) * udata->spitch;
            if (udata->nrows == 1 && dst_off >= last_dst + len && src_off >= last_src + len) {
                udata->dpitch = dst_off - last_dst;
                udata->spitch = src_off - last_src;
                udata->nrows  = 2;
                HGOTO_DONE(SUCCEED);
            }
            if (udata->nrows > 1 && dst_off == last_dst + udata->dpitch && src_off == last_src + udata->spitch) {
                udata->nrows++;
                HGOTO_DONE(SUCCEED);
            }
        }
        if (H5D__compact_iovv_memmanage_flush(udata) < 0)
            HGOTO_ERROR(H5E_IO, H5E_FCNTL, FAIL, "VFD memcpy request failed");
        udata->nrows   = 1;
        udata->len     = len;
        udata->dst_off = dst_off;
        udata->src_off = src_off;
        udata->dpitch  = 0;
        udata->spitch  = 0;
        HGOTO_DONE(SUCCEED);
    }

    /* Retrieve pointer to file driver structure for ctl call */
"""

READ_OLD = """        udata.f_sh   = io_info->f_sh;
        udata.dstbuf = dset_info->buf.vp;
        udata.srcbuf = dset_info->store->compact.buf;

        /* Request that file driver does the memory copy */
        if ((ret_value = H5VM_opvv(mem_max_nseq, mem_curr_seq, mem_size_arr, mem_offset_arr, dset_max_nseq,
                                   dset_curr_seq, dset_size_arr, dset_offset_arr,
                                   H5D__compact_iovv_memmanage_cb, &udata)) < 0)
            HGOTO_ERROR(H5E_IO, H5E_WRITEERROR, FAIL, "vectorized memcpy failed");
"""
READ_NEW = """        udata.f_sh    = io_info->f_sh;
        udata.dstbuf  = dset_info->buf.vp;
        udata.srcbuf  = dset_info->store->compact.buf;
        udata.strided = H5F_SHARED_HAS_FEATURE(io_info->f_sh, H5FD_FEAT_MEMMANAGE_2D);
        udata.nrows   = 0;

        /* Request that file driver does the memory copy */
        if ((ret_value = H5VM_opvv(mem_max_nseq, mem_curr_seq, mem_size_arr, mem_offset_arr, dset_max_nseq,
                                   dset_curr_seq, dset_size_arr, dset_offset_arr,
                                   H5D__compact_iovv_memmanage_cb, &udata)) < 0)
            HGOTO_ERROR(H5E_IO, H5E_WRITEERROR, FAIL, "vectorized memcpy failed");
        if (H5D__compact_iovv_memmanage_flush(&udata) < 0)
            HGOTO_ERROR(H5E_IO, H5E_WRITEERROR, FAIL, "vectorized memcpy failed");
"""
WRITE_OLD = """        udata.f_sh   = io_info->f_sh;
        udata.dstbuf = dset_info->store->compact.buf;
        udata.srcbuf = dset_info->buf.cvp;

        /* Request that file driver does the memory copy */
        if ((ret_value = H5VM_opvv(dset_max_nseq, dset_curr_seq, dset_size_arr, dset_offset_arr, mem_max_nseq,
                                   mem_curr_seq, mem_size_arr, mem_offset_arr, H5D__compact_iovv_memmanage_cb,
                                   &udata)) < 0)
            HGOTO_ERROR(H5E_IO, H5E_WRITEERROR, FAIL, "vectorized memcpy failed");
"""
WRITE_NEW = """        udata.f_sh    = io_info->f_sh;
        udata.dstbuf  = dset_info->store->compact.buf;
        udata.srcbuf  = dset_info->buf.cvp;
        udata.strided = H5F_SHARED_HAS_FEATURE(io_info->f_sh, H5FD_FEAT_MEMMANAGE_2D);
        udata.nrows   = 0;

        /* Request that file driver does the memory copy */
        if ((ret_value = H5VM_opvv(dset_max_nseq, dset_curr_seq, dset_size_arr, dset_offset_arr, mem_max_nseq,
                                   mem_curr_seq, mem_size_arr, mem_offset_arr, H5D__compact_iovv_memmanage_cb,
                                   &udata)) < 0)
            HGOTO_ERROR(H5E_IO, H5E_WRITEERROR, FAIL, "vectorized memcpy failed");
        if (H5D__compact_iovv_memmanage_flush(&udata) < 0)
            HGOTO_ERROR(H5E_IO, H5E_WRITEERROR, FAIL, "vectorized memcpy failed");
"""

VFD_PTR_OLD = """bool
is_device_pointer(const void *ptr)
{
    struct cudaPointerAttributes attributes;
    cudaPointerGetAttributes(&attributes, ptr);
    return (attributes.devicePointer != NULL);
}
"""
VFD_PTR_NEW = """bool
is_device_pointer(const void *ptr)
{
    /* Prototype: classify by memory type. Under HMM (pageable memory access) every host pointer has a
     * devicePointer, so devicePointer != NULL calls all memory device memory. */
    struct cudaPointerAttributes attributes;
    if (cudaPointerGetAttributes(&attributes, ptr) != cudaSuccess) {
        cudaGetLastError();
        return false;
    }
    return attributes.type == cudaMemoryTypeDevice || attributes.type == cudaMemoryTypeManaged;
}
"""
VFD_COPY_OLD = """            check_cudaruntimecall(cudaMemcpy(dst, src, copy_args->len, cpyKind))

            break;
        }
"""
VFD_COPY_NEW_PTR = """            if (cpyKind == cudaMemcpyHostToHost)
                memcpy(dst, src, copy_args->len);
            else
                check_cudaruntimecall(cudaMemcpy(dst, src, copy_args->len, cpyKind))

            break;
        }
"""
VFD_COPY2D = """
#ifdef H5FD_CTL_MEM_COPY_2D
        /* Prototype: strided copy, one cudaMemcpy2D (or a host loop) per request */
        case H5FD_CTL_MEM_COPY_2D:
        {
            const H5FD_ctl_memcpy2d_args_t *a = (const H5FD_ctl_memcpy2d_args_t *)input;
            hbool_t src_on_device, dst_on_device;
            const unsigned char *src;
            unsigned char *dst;

            if (!a)
                H5FD_GDS_GOTO_ERROR(H5E_ARGS, H5E_BADVALUE, FAIL, "invalid arguments to ctl operation");
            src = ((const unsigned char *)a->srcbuf) + a->src_off;
            dst = ((unsigned char *)a->dstbuf) + a->dst_off;
            src_on_device = is_device_pointer(a->srcbuf);
            dst_on_device = is_device_pointer(a->dstbuf);
            if (!src_on_device && !dst_on_device) {
                for (size_t i = 0; i < a->height; i++)
                    memcpy(dst + i * a->dpitch, src + i * a->spitch, a->width);
            }
            else
                check_cudaruntimecall(cudaMemcpy2D(dst, a->dpitch, src, a->spitch, a->width, a->height,
                                                   cudaMemcpyDefault))
            break;
        }
#endif
"""
VFD_FEAT_OLD = """        *flags |= H5FD_FEAT_MEMMANAGE; /* VFD uses CUDA memory management routines */
"""
VFD_FEAT_NEW = VFD_FEAT_OLD + """#ifdef H5FD_FEAT_MEMMANAGE_2D
        *flags |= H5FD_FEAT_MEMMANAGE_2D; /* Prototype: accepts H5FD_CTL_MEM_COPY_2D */
#endif
"""


def main():
    what, src = sys.argv[1], Path(sys.argv[2])
    if what == "hdf5":
        p = src / "src/H5FDpublic.h"
        t = p.read_text()
        t = sub(t, PUBLIC_FEAT, PUBLIC_FEAT_NEW, "feature bit")
        t = sub(t, PUBLIC_OPC, PUBLIC_OPC_NEW, "opcode")
        t = sub(t, PUBLIC_ARGS, PUBLIC_ARGS_NEW, "args struct")
        p.write_text(t)
        p = src / "src/H5Dcompact.c"
        t = p.read_text()
        for old, new, w in [(UD_OLD, UD_NEW, "udata"), (PROTO_OLD, PROTO_NEW, "prototype"), (CB_OLD, CB_NEW, "cb"),
                            (READ_OLD, READ_NEW, "readvv"), (WRITE_OLD, WRITE_NEW, "writevv")]:
            t = sub(t, old, new, w)
        p.write_text(t)
    elif what == "vfd":
        p = src / "src/H5FDgds.c"
        t = p.read_text()
        t = sub(t, VFD_PTR_OLD, VFD_PTR_NEW, "is_device_pointer")
        if "--vfd-ptr-only" in sys.argv:
            t = sub(t, VFD_COPY_OLD, VFD_COPY_NEW_PTR, "memcpy")
        else:
            t = sub(t, VFD_COPY_OLD, VFD_COPY_NEW_PTR + VFD_COPY2D, "memcpy + 2d")
            t = sub(t, VFD_FEAT_OLD, VFD_FEAT_NEW, "feature")
        p.write_text(t)
    else:
        sys.exit(__doc__)
    print("patched", what, src)


if __name__ == "__main__":
    main()
