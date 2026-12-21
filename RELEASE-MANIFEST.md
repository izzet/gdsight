# GDSight release manifest

This repository pins its source dependencies and provenance sources as Git submodules. Clone with
`--recurse-submodules` to check out the exact revisions below. The paper's results were produced with
release `v1.0.2`; `git checkout v1.0.2 && git submodule update` restores that state.

| Path | Role | Source | Pinned commit |
| --- | --- | --- | --- |
| `external/datacrumbs` | tracer build (branch `legacy/develop`) | [izzet/datacrumbs](https://github.com/izzet/datacrumbs) | `4b24f79ac2faf915a59f19a2678152b7ce05a2ec` |
| `external/dfanalyzer` | offline attribution build | [izzet/dfanalyzer](https://github.com/izzet/dfanalyzer) | `6525f47ded068281750c37e03cec3d0dd23aee2f` |
| `external/dftracer` | trace-format provenance | [izzet/dftracer](https://github.com/izzet/dftracer) | `3c2f1d83673f388854ee77c358010dc273f5d596` |
| `external/nixl` | NIXL workload provenance | [ai-dynamo/nixl](https://github.com/ai-dynamo/nixl) | `77d79d88f958c371f6184fafdb03fa90022de995` |

HDF5 1.14.5 and its GDS VFD are not submodules; `chameleon/build_hdf5_gds.sh` fetches and builds
them. `VFD_FORK` selects the VFD: `hpc-io` (the default,
[hpc-io/vfd-gds](https://github.com/hpc-io/vfd-gds) tag `1.0.3`) or `nv-legate`
([nv-legate/vfd-gds](https://github.com/nv-legate/vfd-gds), archived 2026-10-05), the previous
implementation's VFD, which produced the published HDF5 numbers. The two are compared in
[`results/xlayer/hdf5-gds-hpc-io.md`](results/xlayer/hdf5-gds-hpc-io.md).

DataCrumbs and DFAnalyzer are built from these checkouts. The NIXL workload
uses the `nixl-cu12` package, while trace parsing uses `dftracer-utils`; the
NIXL and DFTracer submodules preserve the corresponding source provenance.
