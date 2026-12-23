#!/bin/bash
# 61-h5-m2d.sh — build the F5 prototype: HDF5 2.3.0 + H5FD_CTL_MEM_COPY_2D, and hpc-io vfd-gds 1.0.3 with
# (a) the full patch against it and (b) only the pointer-classification/memcpy patch against stock HDF5 2.3.0.
set -ex
cd ~/src
P=~/repro/survey/bin/patch_h5_memcopy2d.py
rm -rf hdf5-2.3.0-m2d && cp -a hdf5-2.3.0 hdf5-2.3.0-m2d && python3 $P hdf5 hdf5-2.3.0-m2d
diff -ru hdf5-2.3.0/src hdf5-2.3.0-m2d/src > ~/repro/survey/out/hdf5-2.3.0-m2d.diff || true
rm -rf build-hdf5-m2d && cmake -S hdf5-2.3.0-m2d -B build-hdf5-m2d -DCMAKE_BUILD_TYPE=Release -DCMAKE_INSTALL_PREFIX=$HOME/hdf5-2.3-m2d \
  -DHDF5_BUILD_EXAMPLES=OFF -DBUILD_TESTING=OFF -DHDF5_BUILD_FORTRAN=OFF -DHDF5_BUILD_CPP_LIB=OFF -DHDF5_BUILD_JAVA=OFF \
  -DHDF5_ENABLE_ZLIB_SUPPORT=OFF -DHDF5_ENABLE_SZIP_SUPPORT=OFF -DHDF5_BUILD_HL_LIB=ON > /dev/null
cmake --build build-hdf5-m2d -j 32 > /dev/null && cmake --install build-hdf5-m2d > /dev/null
for v in m2d ptr; do
  rm -rf vfd-gds-hpcio-1.0.3-$v && cp -a vfd-gds-hpcio-1.0.3 vfd-gds-hpcio-1.0.3-$v
  if [ $v = m2d ]; then python3 $P vfd vfd-gds-hpcio-1.0.3-$v; H=$HOME/hdf5-2.3-m2d; else python3 $P vfd vfd-gds-hpcio-1.0.3-$v --vfd-ptr-only; H=$HOME/hdf5-2.3; fi
  diff -ru vfd-gds-hpcio-1.0.3/src vfd-gds-hpcio-1.0.3-$v/src > ~/repro/survey/out/vfd-gds-1.0.3-$v.diff || true
  rm -rf build-vfd-$v && cmake -S vfd-gds-hpcio-1.0.3-$v -B build-vfd-$v -DCMAKE_BUILD_TYPE=Release \
    -DCMAKE_INSTALL_PREFIX=$HOME/vfd-gds-$v -DHDF5_DIR=$H/cmake -DCMAKE_PREFIX_PATH=$H \
    -DCUDAToolkit_ROOT=/usr/local/cuda-12.8 -DBUILD_TESTING=OFF > /dev/null
  cmake --build build-vfd-$v -j 16 > /dev/null && cmake --install build-vfd-$v > /dev/null
done
cd ~/repro/survey/bin; C=/usr/local/cuda-12.8
for v in m2d ptr; do
  if [ $v = m2d ]; then H=$HOME/hdf5-2.3-m2d; else H=$HOME/hdf5-2.3; fi; V=$HOME/vfd-gds-$v
  gcc -O2 -o h5_gpu_read_$v h5_gpu_read.c -I$H/include -I$V/include -I$C/include -L$H/lib -L$V/lib -L$C/lib64 \
    -lhdf5 -lhdf5_vfd_gds -lcudart -Wl,-rpath,$H/lib:$V/lib:$C/lib64
  ldd h5_gpu_read_$v | grep -E "hdf5"
done
echo M2D-DONE
