import gzip, json, sys, collections
ev=[]
for ln in gzip.open(sys.argv[1],"rt",errors="replace"):
    ln=ln.strip().rstrip(",")
    if ln.startswith("{"):
        try: ev.append(json.loads(ln))
        except ValueError: pass
agg=collections.defaultdict(lambda:[0,0.0,None,None,set(),0])
for e in ev:
    k=(e.get("cat"),e.get("name")); a=agg[k]; a[0]+=1; d=e.get("dur",0) or 0; a[1]+=d
    ts=e.get("ts",0); a[2]=ts if a[2] is None else min(a[2],ts); a[3]=ts+d if a[3] is None else max(a[3],ts+d); a[4].add(e.get("pid"))
    sz=(e.get("args") or {}).get("size") or (e.get("args") or {}).get("count") or 0
    try: a[5]+=int(sz)
    except: pass
t0=min(a[2] for a in agg.values())
print("%-12s %-34s %8s %10s %9s %9s %4s %12s"%("cat","name","count","sum_ms","first_ms","last_ms","thr","size_sum"))
for k,a in sorted(agg.items(),key=lambda x:-x[1][1]):
    print("%-12s %-34s %8d %10.1f %9.1f %9.1f %4d %12d"%(str(k[0])[:12],str(k[1])[:34],a[0],a[1]/1e3,(a[2]-t0)/1e3,(a[3]-t0)/1e3,len(a[4]),a[5]))
