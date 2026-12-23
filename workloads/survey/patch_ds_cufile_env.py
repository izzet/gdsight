#!/usr/bin/env python3
"""patch_ds_cufile_env.py — local fix for DeepSpeed 0.20.2's GDS handle (deepspeed_py_gds_handle.cpp), survey use only.

Stock code: putenv("CUFILE_ENV_PATH_JSON=$PWD/local_cufile.json") — putenv does not expand $PWD, so cuFile never
reads DeepSpeed's generated config, and the call also replaces any CUFILE_ENV_PATH_JSON the user set.
Fix: keep a user's CUFILE_ENV_PATH_JSON; otherwise set the absolute path of the generated file.
Usage: patch_ds_cufile_env.py PATH/TO/deepspeed/ops/csrc/gds/deepspeed_py_gds_handle.cpp
"""
import sys
p = sys.argv[1]
s = open(p).read()
old = '        putenv("CUFILE_ENV_PATH_JSON=$PWD/local_cufile.json");\n'
new = r'''        // local fix (GDSight survey): putenv does not expand $PWD, and it replaced a user's config.
        {
            const char* user_cfg = getenv("CUFILE_ENV_PATH_JSON");
            if (user_cfg == nullptr || user_cfg[0] == '\0') {
                char cwd[4096];
                if (getcwd(cwd, sizeof(cwd)) != nullptr) {
                    std::string path = std::string(cwd) + "/local_cufile.json";
                    setenv("CUFILE_ENV_PATH_JSON", path.c_str(), 1);
                }
            }
        }
'''
assert s.count(old) == 1, "anchor not found"
s = s.replace(old, new)
if "#include <unistd.h>" not in s:
    s = s.replace("#include <cstdlib>\n", "#include <cstdlib>\n#include <unistd.h>\n", 1)
open(p, "w").write(s)
print("patched", p)
