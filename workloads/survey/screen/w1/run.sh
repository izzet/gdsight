#!/usr/bin/env bash
# W1: read a chunked HDF5 dataset into GPU memory with the HDF5 GDS VFD
cd "$(dirname "$0")" && exec ./reader /mnt/nvme1/gdsight-survey/h5small/chunk256k.h5 default gds
