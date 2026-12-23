import gzip,json,sys
ev=[json.loads(l.strip().rstrip(",")) for l in gzip.open(sys.argv[1],"rt") if l.startswith("{")]
rd=sorted([e for e in ev if e.get("name")=="cuFileReadAsync"],key=lambda e:e["ts"]); t0=rd[0]["ts"]
cm=sorted(e["ts"] for e in ev if e.get("name")=="nvme_setup_cmd" and e["ts"]>=t0)
g=[b-a for a,b in zip(cm,cm[1:])]; big=[x for x in g if x>300]
print(sys.argv[1].split("/")[-1],"cmds",len(cm),"span ms %.1f"%((cm[-1]-cm[0])/1e3),"median gap us",sorted(g)[len(g)//2],"gaps>300us",len(big),"sum %.1f ms"%(sum(big)/1e3))
d=[e["dur"] for e in rd]; print(" call dur us first5",d[:5],"median",sorted(d)[32])
# first nvme cmd after each call start
import bisect
lat=[cm[bisect.bisect_left(cm,e["ts"])]-e["ts"] for e in rd if bisect.bisect_left(cm,e["ts"])<len(cm)]
print(" call-start->next cmd us median",sorted(lat)[len(lat)//2])
