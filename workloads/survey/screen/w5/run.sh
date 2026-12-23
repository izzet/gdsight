#!/usr/bin/env bash
# W5: read a 4 GiB file into GPU memory with KvikIO (4 I/O threads)
cd "$(dirname "$0")" && KVIKIO_NTHREADS=4 exec ~/survey-venv/bin/python read_file.py --file /mnt/nvme1/gdsight-survey/gdsio_write.dat "$@"
