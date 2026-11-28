#!/usr/bin/env python3
"""Summarize runtime-check JSON from run_runtime_check_p2pdma.sh into one CSV row per run."""
import glob, json, os, re, sys, csv

d = sys.argv[1] if len(sys.argv) > 1 else os.path.expanduser("~/repro/rc-p2pdma")
rows = []
for f in sorted(glob.glob(os.path.join(d, "*_r[0-9]*.json"))):
    m = re.match(r"(.+)_(plain|ktrace)_r(\d+)\.json$", os.path.basename(f))
    if not m:
        continue
    try:
        j = json.load(open(f))
    except Exception as e:
        rows.append({"case": m[1], "mode": m[2], "rep": m[3], "verdict": f"BAD JSON {e}"}); continue
    o = j["observation"]; k = o.get("kernel_counts") or {}
    diag = j["sections"].get("Diagnosis", [])
    verdict = "; ".join(f'{c["status"]} {c["check"]}' for c in diag) or "-"
    rows.append({"case": m[1], "mode": m[2], "rep": m[3], "exit": o["exit_code"], "s": o["seconds"],
                 "dev_MiB": round(o["device_read_mib"], 1), "nvfs_reads": o["nvfs_reads"],
                 "p2pdma_map": k.get("pci_p2pdma_map_segment", ""), "nvfs_map": k.get("nvfs_get_p2p_dma_mapping", ""),
                 "filemap_read": k.get("filemap_read", ""), "iomap_dio_rw": k.get("iomap_dio_rw", ""),
                 "verdict": verdict})
w = csv.DictWriter(sys.stdout, fieldnames=list(rows[0].keys()))
w.writeheader(); w.writerows(rows)
