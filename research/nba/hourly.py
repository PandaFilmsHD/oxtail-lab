import json,gzip,time,datetime as dt,collections,sys
from k import *
from mapg import game_of
L=json.load(gzip.open('lines_markets.json.gz','rt'))
vol=lambda m: float(m.get('volume_fp') or 0)
byg=collections.defaultdict(lambda: collections.defaultdict(list))
for t,m in L.items():
    if m.get('src')!='/markets' or vol(m)<200: continue
    g=game_of(m['event_ticker'])
    if g: byg[g['id']][m['series']].append(t)
todo=[]
for gid,d in byg.items():
    todo+=[(gid,t) for t in sorted(d.get('KXNBAGAME',[]))[:1]]
    todo+=[(gid,t) for t in sorted(d.get('KXNBATOTAL',[]),key=lambda t:-vol(L[t]))[:2]]
    todo+=[(gid,t) for t in sorted(d.get('KXNBASPREAD',[]),key=lambda t:-vol(L[t]))[:1]]
import os
C=json.load(gzip.open('hourly.json.gz','rt')) if os.path.exists('hourly.json.gz') else {}
t0=time.time()
for i,(gid,t) in enumerate(todo):
    if t in C: continue
    if time.time()-t0>float(sys.argv[1]): break
    m=L[t]; g=game_of(m['event_ticker']); tip=int(dt.datetime.fromisoformat(g['date'].replace('Z','+00:00')).timestamp())
    try:
        r=get(f"/series/{m['series']}/markets/{t}/candlesticks",{'start_ts':tip-30*3600,'end_ts':tip,'period_interval':60})
        C[t]={'gid':gid,'tip':tip,'h':[[c['end_period_ts'],(c.get('yes_bid') or {}).get('close_dollars'),(c.get('yes_ask') or {}).get('close_dollars')] for c in r.get('candlesticks') or []]}
    except Exception as e: print('err',e,flush=True)
    time.sleep(0.6)
    if len(C)%100==0: json.dump(C,gzip.open('hourly.json.gz','wt'))
json.dump(C,gzip.open('hourly.json.gz','wt')); print(len(C),'of',len(todo),int(time.time()-t0))
