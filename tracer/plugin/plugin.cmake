# GDSight's probes, as four DataCrumbs plugins: one per event layout. The probe files in ../probes
# choose which functions they attach to. gdsight_cufile, gdsight_nvme and gdsight_transport share the
# correlation maps in gdsight_corr.bpf.h, which gdsight_cufile defines.
datacrumbs_add_plugin(
  NAME
  gdsight_cufile
  BPF
  cufile.bpf.c
  DECODER
  cufile_decode.cpp
)
datacrumbs_add_plugin(
  NAME
  gdsight_cudamem
  BPF
  cudamem.bpf.c
  DECODER
  cudamem_decode.cpp
)
datacrumbs_add_plugin(
  NAME
  gdsight_nvme
  BPF
  nvme.bpf.c
  DECODER
  nvme_decode.cpp
)
datacrumbs_add_plugin(
  NAME
  gdsight_transport
  BPF
  transport.bpf.c
  DECODER
  transport_decode.cpp
)
