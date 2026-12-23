#!/usr/bin/env python3
"""nixl_reg.py — how long NIXL takes to register a GPU buffer with a GDS backend, and a read into it.

Creates a NIXL agent with one backend (--backend GDS or GDS_MT), registers a fresh --gib GiB CUDA tensor
(the step a loader such as ModelExpress takes before reading checkpoint files into GPU memory), then reads
--read-gib from FILE into it through the backend and checks the bytes against a CPU read.
Prints one JSON line.
"""
import argparse, hashlib, json, os, time

ap = argparse.ArgumentParser()
ap.add_argument("--backend", default="GDS_MT")
ap.add_argument("--gib", type=float, default=4.0)
ap.add_argument("--read-gib", type=float, default=1.0)
ap.add_argument("--file", default="/mnt/nvme1/gdsight-survey/ckpt7b/model-00001-of-00004.safetensors")
a = ap.parse_args()

import torch  # noqa: E402
from nixl_cu12._api import nixl_agent, nixl_agent_config  # noqa: E402

torch.cuda.init(); torch.empty(1, device="cuda:0"); torch.cuda.synchronize()
agent = nixl_agent("NIXLREG", nixl_agent_config(backends=[a.backend]))
buf = torch.empty(int(a.gib * 2**30), dtype=torch.uint8, device="cuda:0"); torch.cuda.synchronize()

t = time.perf_counter()
vram = agent.register_memory(buf, backends=[a.backend])
reg_s = time.perf_counter() - t

n = int(a.read_gib * 2**30)
fd = os.open(a.file, os.O_RDONLY | os.O_DIRECT)
t = time.perf_counter()
fdesc = agent.register_memory([(0, n, fd, "")], "FILE", backends=[a.backend])
file_reg_s = time.perf_counter() - t
src = agent.get_xfer_descs([(0, n, fd)], "FILE")
dst = agent.get_xfer_descs([(buf.data_ptr(), n, 0)], "VRAM")
t = time.perf_counter()
h = agent.initialize_xfer("READ", dst, src, "NIXLREG", backends=[a.backend])
agent.transfer(h)
while agent.check_xfer_state(h) not in ("DONE", "ERR"):
    pass
state = agent.check_xfer_state(h)
torch.cuda.synchronize()
rd_s = time.perf_counter() - t
with open(a.file, "rb") as f:
    cpu = hashlib.sha256(f.read(n)).hexdigest()
gpu = hashlib.sha256(buf[:n].cpu().numpy().tobytes()).hexdigest()
agent.release_xfer_handle(h)
agent.deregister_memory(fdesc, backends=[a.backend]); agent.deregister_memory(vram, backends=[a.backend])
os.close(fd)
print(json.dumps(dict(workload="nixl_reg", backend=a.backend, gib=a.gib, register_s=round(reg_s, 4),
                      file_register_s=round(file_reg_s, 4), read_gib=a.read_gib, read_state=state,
                      read_gib_s=round(n / rd_s / 2**30, 3), match=gpu == cpu)))
