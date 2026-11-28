"""Patch nvidia-uvm 570.211.01: map device-P2P pages to the CPU with vm_insert_pages in batches.

uvm_va_range_device_p2p_map_cpu() calls vm_insert_page() once per 4 KiB page, taking the page-table lock
each time. vm_insert_pages() (Linux 5.8+) inserts a batch under one lock per page-table page. Same pages,
same order, same error handling (unmap the range on failure). Usage: patch_uvm_batch.py SRC_DIR
"""
import sys

path = sys.argv[1] + "/nvidia-uvm/uvm_va_range_device_p2p.c"
s = open(path).read()

old = """    for (i = device_p2p_range->offset >> PAGE_SHIFT, va = vma->vm_start; va < vma->vm_end; i++, va += PAGE_SIZE) {
        struct page *page = p2p_mem_get_page(p2p_mem, i);
        int ret;

        if (!page) {
            status = NV_ERR_FATAL_ERROR;
            goto error;
        }

        // Takes a reference on the page. We know the page can't be freed
        // (ie. have a refcount of 0) because the va_range exists and it has
        // a reference on the uvm_device_p2p_mem_t and hence the underlying
        // pages.
        ret = vm_insert_page(vma, va, page);
        if (ret) {
            status = errno_to_nv_status(ret);
            goto error;
        }
    }

    return NV_OK;
"""
new = """    // GDSight experiment: insert the pages in batches with vm_insert_pages(), one page-table lock per
    // batch instead of one per 4 KiB page. Each insert still takes a reference on the page, as before.
    {
        enum { UVM_P2P_MAP_BATCH = 512 };
        struct page **batch = kmalloc_array(UVM_P2P_MAP_BATCH, sizeof(*batch), GFP_KERNEL);
        unsigned long n = 0;
        NvU64 batch_va = vma->vm_start;

        if (!batch)
            return NV_ERR_NO_MEMORY;

        for (i = device_p2p_range->offset >> PAGE_SHIFT, va = vma->vm_start; va < vma->vm_end; i++, va += PAGE_SIZE) {
            struct page *page = p2p_mem_get_page(p2p_mem, i);

            if (!page) {
                status = NV_ERR_FATAL_ERROR;
                break;
            }
            if (n == 0)
                batch_va = va;
            batch[n++] = page;
            if (n == UVM_P2P_MAP_BATCH || va + PAGE_SIZE >= vma->vm_end) {
                unsigned long left = n;
                int ret = vm_insert_pages(vma, batch_va, batch, &left);

                if (ret || left) {
                    status = errno_to_nv_status(ret ? ret : -EFAULT);
                    break;
                }
                n = 0;
            }
        }
        kfree(batch);
        if (status != NV_OK)
            goto error;
    }

    return NV_OK;
"""
assert s.count(old) == 1, "anchor not found"
s = s.replace(old, new)
open(path, "w").write(s)
print("patched", path)
