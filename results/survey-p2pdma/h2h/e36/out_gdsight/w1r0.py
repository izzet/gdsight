import gzip,json,sys,collections
C=collections.Counter; ev=[json.loads(l.strip().rstrip(",")) for l in gzip.open(sys.argv[1],"rt") if l.startswith("{")]
cr=[e for e in ev if e.get("name")=="cuFileRead"]
print("cuFileRead",len(cr),"sizes",C(e["args"]["size"] for e in cr).most_common(3),"p50 us",sorted(e["dur"] for e in cr)[len(cr)//2])
print("bufs host-like(<0x7f00..)",sum(1 for e in cr if e["args"]["buf"]<0x7f0000000000),"aligned off",sum(1 for e in cr if e["args"]["offset"]%4096==0))
pr=[e for e in ev if e.get("name")=="pread" and e.get("cat")=="cufile"]; print("cufile preads",len(pr),C((e.get("args") or {}).get("size") for e in pr).most_common(3))
nv=[e for e in ev if e.get("name")=="nvme_setup_cmd"]; print("nvme",len(nv),C((e.get("args") or {}).get("size") for e in nv).most_common(3))
print("p2p", sum(1 for e in ev if e.get("cat")=="p2pdma"))
