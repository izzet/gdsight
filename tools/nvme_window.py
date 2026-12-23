#!/usr/bin/env python3
"""nvme_window.py — device read/write bytes (block-layer nvme_setup_cmd events) and the union of cuFileRead
intervals in a time window of a GDSight trace, plus the time the bytes would take at given drive rates.
Usage: nvme_window.py TRACE START_S END_S   (seconds from the first event; rates 3.1 / 0.97 GB/s, this node)
"""
import gzip, json, sys
ev=[]
with gzip.open(sys.argv[1],'rt',encoding='utf-8',errors='replace') as f:
    for line in f:
        line=line.strip().rstrip(',')
        if not line.startswith('{'): continue
        try: ev.append(json.loads(line))
        except: pass
t0=min(e['ts'] for e in ev if 'ts' in e)
lo,hi=float(sys.argv[2])*1e6+t0, float(sys.argv[3])*1e6+t0
nv=[e for e in ev if e.get('name')=='nvme_setup_cmd' and lo<=e['ts']<hi]
rd=sum(e['args']['size'] for e in nv if e['args']['op']==0); wr=sum(e['args']['size'] for e in nv if e['args']['op']==1)
cr=[e for e in ev if e.get('name')=='cuFileRead' and lo<=e['ts']<hi]
# busy: union of cuFileRead intervals
iv=sorted((e['ts'],e['ts']+e.get('dur',0)) for e in cr); busy=0; cur=None
for a,b in iv:
    if cur and a<=cur[1]: cur[1]=max(cur[1],b)
    else:
        if cur: busy+=cur[1]-cur[0]
        cur=[a,b]
if cur: busy+=cur[1]-cur[0]
span=(hi-lo)/1e6
print(f"window {span:.1f}s: device reads {rd/2**30:.2f} GiB, writes {wr/2**30:.2f} GiB; cuFileRead {len(cr)} calls, union busy {busy/1e6:.2f}s")
print(f"at drive rates 3.1 GB/s read, 0.97 GB/s write: {rd/3.1e9+wr/0.97e9:.2f}s of {span:.1f}s")
