import gzip,json,sys,collections
ev=[]
for ln in gzip.open(sys.argv[1],"rt",errors="replace"):
    ln=ln.strip().rstrip(",")
    if ln.startswith("{"):
        try: e=json.loads(ln)
        except: continue
        if e.get("ph")=="X": ev.append(e)
ev.sort(key=lambda e:e["ts"])
th=collections.defaultdict(lambda: collections.defaultdict(lambda:[0,0.0]))
for e in ev: t=th[e["pid"]][e["name"]]; t[0]+=1; t[1]+=e.get("dur",0)
for p,d in th.items(): print("thread",p, {k:(v[0],round(v[1]/1e6,3)) for k,v in d.items()})
W=[e for e in ev if e["name"] in("cuFileRead","cudaMemcpy")]
t0=W[0]["ts"]; t1=max(e["ts"]+e["dur"] for e in W); print("read-phase window s",(t1-t0)/1e6)
inw=collections.defaultdict(lambda:[0,0.0])
for e in ev:
    if t0<=e["ts"]<=t1: inw[(e["pid"],e["name"])][0]+=1; inw[(e["pid"],e["name"])][1]+=e["dur"]
for k,v in sorted(inw.items(),key=lambda x:-x[1][1]): print(" in-window",k,v[0],round(v[1]/1e6,3))
main=W[0]["pid"]; M=[e for e in ev if e["pid"]==main and t0<=e["ts"]<=t1]
busy=0;last=t0;gaps=[]
for e in M:
    s,f=e["ts"],e["ts"]+e["dur"]
    if s>last: gaps.append(s-last)
    busy+=max(0,f-max(s,last)); last=max(last,f)
print("main thread traced-busy s",busy/1e6,"untraced gaps s",sum(gaps)/1e6,"n gaps",len(gaps))
gs=sorted(gaps); print("gap p50/p99 us",gs[len(gs)//2],gs[int(len(gs)*.99)])
big=[e for e in W if e["name"]=="cuFileRead" and e["args"]["size"]==262144]
print("chunk reads",len(big),"sum dur s",sum(e["dur"] for e in big)/1e6)
mc=[e for e in W if e["name"]=="cudaMemcpy"]
print("memcpy kinds",collections.Counter(e["args"]["offset"] for e in mc),"sizes",collections.Counter(e["args"]["size"] for e in mc).most_common(3))
ds=sorted(e["dur"] for e in mc); print("memcpy dur us p50/p99/mean",ds[len(ds)//2],ds[int(len(ds)*.99)],sum(ds)/len(ds))
# memcpys between consecutive chunk reads
idx=[i for i,e in enumerate(W) if e["name"]=="cuFileRead" and e["args"]["size"]==262144]
per=collections.Counter()
for a,b in zip(idx,idx[1:]+[len(W)]): per[sum(1 for e in W[a+1:b] if e["name"]=="cudaMemcpy")]+=1
print("memcpys after each chunk read",per.most_common(5))
# chunk read pattern: offsets order and buffers
print("first chunk offsets",[ (e["args"]["offset"],hex(e["args"]["buf"])) for e in big[:4]])
print("distinct chunk-read bufs",len(set(e["args"]["buf"] for e in big)))
print("memcpy dst first 3",[hex(e["args"]["buf"]) for e in mc[:3]], "dst stride", mc[1]["args"]["buf"]-mc[0]["args"]["buf"])
