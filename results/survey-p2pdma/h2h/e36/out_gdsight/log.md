# GDSight screening log
05:29:40 | ls+cat run.sh w1..w5 | inventory workloads
05:29:40 | cat programs + tool headers | understand workloads and tools
05:29:47 | sed op_table.py docstring; gds-diag README/doc ls | learn analysis tools
05:29:52 | cat gds-diag README + runtime-check help | learn runtime-check
05:30:01 | baseline untraced runs w1..w5 with cache drop + ls data files | get baseline timings
05:30:52 | LD_DEBUG=files on each run.sh, grep libcufile/libcudart | find libs to point GDSight probes at
05:31:33 | readlink cuda/cufile libs; LD_DEBUG=libs w3 to see which libcufile binds | resolve exact libs
05:31:47 | ln libcufile-wheel -> cuda-12.8 libcufile.so.1.13.1; trace_cmd w1 -> w1_base.pfw.gz | first GDSight trace of W1
05:32:26 | grep app output in w1_base.log; op_table w1_base | per-op classification W1
05:32:41 | write summ.py (event name/cat counts, total dur, span, per-thread) and run on w1_base | where does W1 time go
05:32:55 | inspect cudaMemcpy args in w1 trace; reader usage/strings | understand W1 copies and options
05:33:12 | w1 variants: sec2, gdshost, rdcc 0 / 268435456 / 536870912 (cold cache) | test what changes W1 time
05:34:10 | trace w1 reader default sec2 + summ.py | compare copy pattern of the 17x faster sec2 path
05:34:54 | gds-diag runtime-check --kernel-trace on w1 | corroborate data path W1
05:35:15 | trace w1 rdcc=0 gds + op_table + summ | see why the chunk-cache-off mitigation is 9x slower
05:38:39 | ln libcufile-wheel -> survey-venv wheel libcufile.so.0 (original target) | W2/W5 load the survey-venv wheel
05:38:57 | trace w2 run.sh + summ.py | first GDSight trace of W2
05:39:40 | op_table w2_base (classes) | classify W2 reads
05:39:58 | grep kvikio driver-open API; copy loader.py -> out/w2_loader_fix.py with --preopen (driver_open before t0) | test moving cuFile init out of the load
05:40:10 | add --register to w2_loader_fix; run variants (base, preopen, NTHREADS=8, register) cold x2 | measure W2 fixes
05:41:05 | trace w2_loader_fix --preopen 1 + summ + op_table classes + per-thread cuFileRead | see what remains after init moved out
05:41:48 | trace w2 --preopen 1 with KVIKIO_NTHREADS=8; threads/span of cuFileRead | why 8 pool threads gave no gain
05:42:27 | w2 preopen: only-A (--nb 1), only-B (--na 0) cold | split W2 I/O phase cost
05:42:49 | ln libcufile-wheel -> cuda-12.8 libcufile 1.13.1, libcudart -> vllm-venv cudart; trace w3 + summ | first GDSight trace of W3
05:43:33 | op_table w3_base classes + w3 untraced runs flags 0xf / 0x0 / -1 | classify W3 and test stream flags
05:44:18 | trace w3 --flags 0xf + summ + op_table + read-phase NVMe concurrency script | what 0xf changes
05:45:05 | w3 flags 0x7 / 0xf with cuFile from CUDA 13.5 via LD_LIBRARY_PATH (untraced) | does a newer cuFile fix 0x7
05:45:34 | restore both symlinks to original targets (W4 loads survey-venv cufile wheel + cuda-12.8 libcudart.so); trace w4 + summ | first GDSight trace of W4
05:46:29 | write w4tl.py (timeline of register/read/deregister/memcpy phases) run on w4_base | find W4 critical path
05:46:43 | w4 untraced: default, --no-register, --nogds, --threads 8, --threads 32 (cold) | measure W4 alternatives
05:48:04 | trace w4 --no-register + w4tl.py + op_table classes | confirm what --no-register removes
05:48:56 | trace w5 + summ + op_table classes + iostat-free timeline | first GDSight trace of W5
05:49:38 | gds-diag runtime-check --kernel-trace w5; w5 untraced --register / --threads 8 / --task-size 16MiB | confirm W5 path and headroom
05:50:28 | ln libcufile-wheel -> cuda-12.8 libcufile; trace w1 reader default gdshost + summ; restore link | see if GDS VFD + host buffer avoids the per-row copies
05:51:27 | kill my op_table PID 192159 (running 15+ min on 262K ops); own script w1r0.py on w1_rdcc0 (sizes, p2p, nvme cmd sizes, nested pread sizes) | op_table too slow at this op count
05:51:58 | df home/out dir; ls hdf5 bin for h5repack | can I test a rechunked copy
05:52:10 | h5repack original -> out/rows.h5 (CHUNK=32x8192) + out/conti.h5 (CONTI) + cp control; run reader gds/sec2 warm on all three (on /dev/sda3) | isolate effect of chunk shape on the per-row copies
05:52:48 | ln cufile link->cuda-12.8; trace reader out/rows.h5 gds + out/conti.h5 gds, summ + w1r0; restore link | evidence for rechunk fix
05:53:58 | w3gap.py: NVMe inter-command gaps + per-call duration in read phase, 0x7 vs 0xf | where W3 0x7 loses time
05:54:13 | w2: time driver_open alone; preopen with KVIKIO_GDS_THRESHOLD=0 and =4096 (cold x2) | size cuFile init and small-read path alternatives
05:54:44 | gds-diag runtime-check --kernel-trace on w2, w3, w4 (cold) | data-path verdict per workload
05:55:29 | verify symlinks restored, rm big h5 copies, list outputs, count log lines + custom code lines | wrap up
