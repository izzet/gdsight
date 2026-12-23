# SPDX-License-Identifier: MIT
#
# GDSight tracer: DataCrumbs built with GDSight's plugins (plugin/), and datacrumbs-utils, both at
# pinned commits, plus the host config GDSight traces with (probes/).
#
#   cmake -S tracer -B build/tracer -G Ninja -DCMAKE_INSTALL_PREFIX=$HOME/gdsight
#   cmake --build build/tracer
#
# The two projects are external projects, so the build installs them into CMAKE_INSTALL_PREFIX as
# it goes; `cmake --build` is the whole build. The probe files land in
# <prefix>/share/gdsight/probes, and the command that traces an app is <prefix>/bin/gdsight-trace.
#
# Needs what DataCrumbs needs: clang, bpftool and libbpf, json-c, yaml-cpp, a kernel with BTF.
# Pass their locations through CMAKE_PREFIX_PATH or the environment as for DataCrumbs itself.
cmake_minimum_required(VERSION 3.22)
project(gdsight_tracer LANGUAGES NONE)

include(ExternalProject)

# The top of the DataCrumbs plugin stack in izzet/datacrumbs (branch fix/file-metadata) and
# the matching datacrumbs-utils commit (branch fix/auto-realpath).
# docs/design/datacrumbs-plugins.md describes the stack.
set(GDSIGHT_DATACRUMBS_REPOSITORY
    "https://github.com/izzet/datacrumbs.git"
    CACHE STRING "DataCrumbs repository")
# The pinned commits are not cache variables, so an existing build folder follows them when the
# repository is updated. -D still overrides.
if(NOT DEFINED GDSIGHT_DATACRUMBS_COMMIT)
  set(GDSIGHT_DATACRUMBS_COMMIT "bee7515768001013d79ca3e93851c47ba1939d3c")
endif()
set(GDSIGHT_DATACRUMBS_UTILS_REPOSITORY
    "https://github.com/izzet/datacrumbs-utils.git"
    CACHE STRING "datacrumbs-utils repository")
if(NOT DEFINED GDSIGHT_DATACRUMBS_UTILS_COMMIT)
  set(GDSIGHT_DATACRUMBS_UTILS_COMMIT "045c53efbce45822b88e65294091adef2ca00459")
endif()
set(GDSIGHT_DATACRUMBS_SOURCE_DIR
    ""
    CACHE PATH "Build this DataCrumbs checkout instead of fetching the pinned commit")
set(GDSIGHT_DATACRUMBS_UTILS_SOURCE_DIR
    ""
    CACHE PATH "Build this datacrumbs-utils checkout instead of fetching the pinned commit")
set(GDSIGHT_PROBE_MANAGER
    "LOCAL"
    CACHE STRING "Probe signing: LOCAL (Unix socket on this machine, no munge) or CLUSTER (munge)")
set_property(CACHE GDSIGHT_PROBE_MANAGER PROPERTY STRINGS LOCAL CLUSTER)
set(GDSIGHT_TRACE_DIR
    "/tmp"
    CACHE PATH "Directory datacrumbs writes traces to")

if(NOT GDSIGHT_PROBE_MANAGER MATCHES "^(LOCAL|CLUSTER)$")
  message(FATAL_ERROR "GDSIGHT_PROBE_MANAGER must be LOCAL or CLUSTER, not '${GDSIGHT_PROBE_MANAGER}'")
endif()

# Settings both projects get.
set(_common_cache_args
    -DCMAKE_BUILD_TYPE:STRING=Release
    -DCMAKE_INSTALL_PREFIX:PATH=${CMAKE_INSTALL_PREFIX}
    -DCMAKE_PREFIX_PATH:STRING=${CMAKE_PREFIX_PATH})
foreach(_var CMAKE_C_COMPILER CMAKE_CXX_COMPILER)
  if(DEFINED ${_var})
    list(APPEND _common_cache_args -D${_var}:FILEPATH=${${_var}})
  endif()
endforeach()

# DataCrumbs reads the user's name from $USER, which a container may not set.
set(_user "$ENV{USER}")
if(NOT _user)
  execute_process(COMMAND id -un OUTPUT_VARIABLE _user OUTPUT_STRIP_TRAILING_WHITESPACE)
endif()

set(_datacrumbs_cache_args
    ${_common_cache_args}
    -DDATACRUMBS_USER:STRING=${_user}
    -DDATACRUMBS_INSTALL_USER:STRING=${_user}
    -DDATACRUMBS_PLUGIN_DIRS:STRING=${CMAKE_CURRENT_SOURCE_DIR}/plugin
    -DDATACRUMBS_PLUGIN_SYS_IO:BOOL=ON
    -DDATACRUMBS_TRACE_ALL_PROCESSES_OPT:BOOL=ON
    -DDATACRUMBS_PROBE_MANAGER:STRING=${GDSIGHT_PROBE_MANAGER}
    -DDATACRUMBS_CONFIGURED_TRACE_DIR:STRING=${GDSIGHT_TRACE_DIR})
foreach(_var BPFTOOL_EXECUTABLE DATACRUMBS_KERNEL_HEADERS_PATH)
  if(DEFINED ${_var})
    list(APPEND _datacrumbs_cache_args -D${_var}:STRING=${${_var}})
  endif()
endforeach()

if(GDSIGHT_DATACRUMBS_SOURCE_DIR)
  set(_datacrumbs_source SOURCE_DIR ${GDSIGHT_DATACRUMBS_SOURCE_DIR} DOWNLOAD_COMMAND "")
else()
  set(_datacrumbs_source GIT_REPOSITORY ${GDSIGHT_DATACRUMBS_REPOSITORY} GIT_TAG
                         ${GDSIGHT_DATACRUMBS_COMMIT})
endif()
ExternalProject_Add(
  datacrumbs
  ${_datacrumbs_source}
  CMAKE_CACHE_ARGS ${_datacrumbs_cache_args}
  BUILD_ALWAYS TRUE
  USES_TERMINAL_CONFIGURE TRUE
  USES_TERMINAL_BUILD TRUE)
ExternalProject_Get_Property(datacrumbs SOURCE_DIR)
set(_datacrumbs_source_dir ${SOURCE_DIR})

if(GDSIGHT_DATACRUMBS_UTILS_SOURCE_DIR)
  set(_utils_source SOURCE_DIR ${GDSIGHT_DATACRUMBS_UTILS_SOURCE_DIR} DOWNLOAD_COMMAND "")
else()
  set(_utils_source GIT_REPOSITORY ${GDSIGHT_DATACRUMBS_UTILS_REPOSITORY} GIT_TAG
                    ${GDSIGHT_DATACRUMBS_UTILS_COMMIT})
endif()
ExternalProject_Add(
  datacrumbs_utils
  ${_utils_source}
  DEPENDS datacrumbs
  CMAKE_CACHE_ARGS ${_common_cache_args} -DDATACRUMBS_INSTALL_DIR:PATH=${CMAKE_INSTALL_PREFIX}
  BUILD_ALWAYS TRUE
  USES_TERMINAL_CONFIGURE TRUE
  USES_TERMINAL_BUILD TRUE)

# The host config, gdsight.yaml: every layer, for both GDS transports. A function the machine does
# not have (nvidia-fs on a P2PDMA machine) does not attach and the rest runs. Sign it with
# datacrumbs_probe_configurator to trace with it. cudamem.yaml is an optional extra entry (see its
# header).
set(_probes ${CMAKE_CURRENT_SOURCE_DIR}/probes)
set(_sys_io ${_datacrumbs_source_dir}/etc/datacrumbs/plugins/sys_io/capture.yaml)
set(_out ${CMAKE_INSTALL_PREFIX}/share/gdsight/probes)
# Each entry is <name>|<fragment>|<fragment>...; '|' rather than ';' keeps an entry one list
# element, and the fragments one command argument.
set(_host_configs
    "gdsight|${_sys_io}|${_probes}/cufile.yaml|${_probes}/nvme.yaml|${_probes}/nvidiafs.yaml|${_probes}/p2pdma.yaml"
)
set(_outputs)
foreach(_entry IN LISTS _host_configs)
  string(REPLACE "|" ";" _parts "${_entry}")
  list(GET _parts 0 _name)
  list(REMOVE_AT _parts 0)
  string(REPLACE ";" "|" _fragments "${_parts}")
  # The sys_io entry comes from the DataCrumbs source, which exists only once the datacrumbs
  # target has run, so it is not a file dependency; the target dependency orders it.
  set(_local_parts ${_parts})
  list(REMOVE_ITEM _local_parts ${_sys_io})
  add_custom_command(
    OUTPUT ${_out}/${_name}.yaml
    COMMAND ${CMAKE_COMMAND} -DNAME=${_name} -DOUTPUT=${_out}/${_name}.yaml
            -DFRAGMENTS=${_fragments} -P ${CMAKE_CURRENT_SOURCE_DIR}/cmake/compose_host_config.cmake
    DEPENDS ${_local_parts} ${CMAKE_CURRENT_SOURCE_DIR}/cmake/compose_host_config.cmake datacrumbs
    COMMENT "Writing ${_name}.yaml"
    VERBATIM)
  list(APPEND _outputs ${_out}/${_name}.yaml)
endforeach()
add_custom_command(
  OUTPUT ${_out}/cudamem.yaml
  COMMAND ${CMAKE_COMMAND} -E copy ${_probes}/cudamem.yaml ${_out}/cudamem.yaml
  DEPENDS ${_probes}/cudamem.yaml
  VERBATIM)
list(APPEND _outputs ${_out}/cudamem.yaml)
add_custom_target(gdsight_host_configs ALL DEPENDS ${_outputs})
add_dependencies(gdsight_host_configs datacrumbs_utils)

# gdsight-trace runs one app under the tracer and keeps its trace (docs/design/gdsight-trace.md).
configure_file(
  bin/gdsight-trace.in ${CMAKE_CURRENT_BINARY_DIR}/gdsight-trace @ONLY
  FILE_PERMISSIONS OWNER_READ OWNER_WRITE OWNER_EXECUTE GROUP_READ GROUP_EXECUTE WORLD_READ
                   WORLD_EXECUTE)
add_custom_command(
  OUTPUT ${CMAKE_INSTALL_PREFIX}/bin/gdsight-trace
  COMMAND ${CMAKE_COMMAND} -E make_directory ${CMAKE_INSTALL_PREFIX}/bin
  COMMAND ${CMAKE_COMMAND} -E copy ${CMAKE_CURRENT_BINARY_DIR}/gdsight-trace
          ${CMAKE_INSTALL_PREFIX}/bin/gdsight-trace
  DEPENDS ${CMAKE_CURRENT_BINARY_DIR}/gdsight-trace
  COMMENT "Installing gdsight-trace"
  VERBATIM)
add_custom_target(gdsight_trace_command ALL DEPENDS ${CMAKE_INSTALL_PREFIX}/bin/gdsight-trace)
add_dependencies(gdsight_trace_command datacrumbs_utils)
