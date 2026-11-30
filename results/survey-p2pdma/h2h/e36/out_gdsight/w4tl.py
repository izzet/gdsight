import gzip,json,sys
ev=[json.loads(l.strip().rstrip(",")) for l in gzip.open(sys.argv[1],"rt") if l.startswith("{")]
cf=[e for e in ev if e.get("cat")=="cufile"]; t0=min(e["ts"] for e in cf if e["name"].startswith("cuFile"))
for e in sorted(cf,key=lambda e:e["ts"]):
    if e["name"] in ("cuFileBufRegister","cuFileBufDeregister","cuFileHandleRegister","cudaMemcpy"):
        print("%-20s start %8.1f ms dur %8.1f ms args %s"%(e["name"],(e["ts"]-t0)/1e3,e["dur"]/1e3,e.get("args")))
rd=sorted([e for e in cf if e["name"]=="cuFileRead"],key=lambda e:e["ts"])
# cluster reads into phases separated by >50ms gaps of no read in flight
ph=[]; end=-1
for e in rd:
    if e["ts"]>end+50000: ph.append([e["ts"],e["ts"]+e["dur"],0,0])
    end=max(end,e["ts"]+e["dur"]); ph[-1][1]=end; ph[-1][2]+=1; ph[-1][3]+=e["args"]["size"]
for a,b,n,s in ph: print("read phase %8.1f-%8.1f ms  n=%d  %.2f GB  %.2f GB/s"%((a-t0)/1e3,(b-t0)/1e3,n,s/1e9,s/(b-a)/1e3))
import collections; print("read sizes",collections.Counter(e["args"]["size"] for e in rd).most_common(4))
