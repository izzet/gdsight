# window.py: what happens (event names, per thread, time) inside the cuFileHandleRegister call
import gzip, json, sys, collections
ev = []
for l in gzip.open(sys.argv[1], "rt"):
    l = l.strip().rstrip(",")
    if l.startswith("{") and '"ph":"M"' not in l:
        try: ev.append(json.loads(l))
        except ValueError: pass
reg = [e for e in ev if e.get("name") == "cuFileHandleRegister"][0]
s, t = reg["ts"], reg["ts"] + reg["dur"]
inside = [e for e in ev if s <= e.get("ts", 0) <= t and e is not reg]
c = collections.Counter((e.get("cat"), e.get("name"), e.get("pid") == reg.get("pid")) for e in inside)
print("register thread", reg.get("pid"), "dur_ms", reg["dur"] / 1e3, "args", reg.get("args"))
for k, v in c.most_common(15): print(v, k, "busy_ms %.1f" % (sum(e.get("dur", 0) for e in inside if (e.get("cat"), e.get("name"), e.get("pid") == reg.get("pid")) == k) / 1e3))
same = sorted((e for e in inside if e.get("pid") == reg.get("pid")), key=lambda e: e["ts"])
gaps = sorted(((b["ts"] - (a["ts"] + a.get("dur", 0)), a.get("name"), b.get("name"), (a["ts"] - s) / 1e3) for a, b in zip([reg] + same, same + [reg])), reverse=True)[:6]
print("largest gaps on the register thread (us, before, after, at_ms):", gaps)
fn = collections.Counter(e["args"].get("fname", e["args"].get("path", "?")) for e in inside if e.get("name") == "openat" and isinstance(e.get("args"), dict))
print("openat targets:", fn.most_common(8))
