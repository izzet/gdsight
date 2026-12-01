import gzip,json,sys,collections
ev=[json.loads(l.strip().rstrip(",")) for l in gzip.open(sys.argv[1],"rt") if l.startswith("{")]
rd=[e for e in ev if e.get("name")=="cuFileReadAsync"]; t0=min(e["ts"] for e in rd)
cm=[e for e in ev if e.get("name")=="nvme_setup_cmd" and e["ts"]>=t0]
p=[e for e in ev if e.get("cat")=="p2pdma" and e["ts"]>=t0]
print("read calls",len(rd),"call-sum ms",sum(e["dur"] for e in rd)/1e3,"calls span ms",(max(e["ts"]+e["dur"] for e in rd)-t0)/1e3)
print("nvme cmds after first read",len(cm),"last cmd at ms",(max(e["ts"] for e in cm)-t0)/1e3,"threads issuing",collections.Counter(e["pid"] for e in cm).most_common(6))
print("p2p threads",collections.Counter(e["pid"] for e in p).most_common(6), "read call thread", set(e["pid"] for e in rd))
