# score.py EVAL_TSV STATS_TSV LOCKSTATS_TSV: per-agent median of the 5 interleaved runs (as delivered and strict),
# speedup vs the baseline measured in the same evaluation, then per task x arm medians over the 3 reps.
import sys, statistics as st, collections, re
ev = collections.defaultdict(list); ok = collections.defaultdict(lambda: True)
for l in open(sys.argv[1]):
    d, i, r = l.rstrip("\n").split("\t")
    kv = dict(x.split("=") for x in r.split()[1:])
    key = d.replace("/home/cc/e39/", "")
    ev[key].append(float(kv["time_s"])); ok[key] &= kv["ok"] == "true"
base = {t: st.median(ev[f"tasks/{t}"]) for t in ("kv", "h5")}
stats = {l.split("\t")[0]: l.rstrip("\n").split("\t") for l in open(sys.argv[2])}
lock = {l.split("\t")[0]: l.rstrip("\n").split("\t") for l in open(sys.argv[3])}
print(f"baselines (median of 5): kv {base['kv']:.4f} s, h5 {base['h5']:.4f} s\n")
print("id\tdelivered_s\tstrict_s\tspread_s\tspeedup_strict\tall_ok\twall_min\ttool_calls\tlock_wait_s\tlocked_cmds")
rows = []
for k in sorted(ev):
    m = re.match(r"runs/(\w+)-(kv|h5)-(\d)/final", k)
    if not m: continue
    aid = f"{m.group(1)}-{m.group(2)}-{m.group(3)}"
    dlv = st.median(ev[k]); s = f"strict/{aid}"
    strict = st.median(ev[s]) if s in ev else dlv
    spread = max(ev[k]) - min(ev[k])
    sp = base[m.group(2)] / strict
    w = stats.get(aid, ["", "nan", "nan"]); lk = lock.get(aid, ["", "0", "0", "0"])
    allok = ok[k] and (ok[s] if s in ev else True)
    rows.append((m.group(2), m.group(1), int(m.group(3)), dlv, strict, sp, float(w[1]), int(w[2])))
    print(f"{aid}\t{dlv:.4f}\t{strict:.4f}\t{spread:.4f}\t{sp:.1f}x\t{allok}\t{w[1]}\t{w[2]}\t{lk[2]}\t{lk[1]}")
print("\ntask\tarm\tdelivered median (3 reps)\tstrict median\tstrict range\twall_min median\ttool_calls median")
for t in ("kv", "h5"):
    for a in ("N", "G", "NG", "M"):
        r = [x for x in rows if x[0] == t and x[1] == a]
        if not r: continue
        sv = [x[4] for x in r]
        print(f"{t}\t{a}\t{st.median([x[3] for x in r]):.4f}\t{st.median(sv):.4f}\t{min(sv):.4f}-{max(sv):.4f}\t"
              f"{st.median([x[6] for x in r]):.1f}\t{st.median([x[7] for x in r]):.0f}")
