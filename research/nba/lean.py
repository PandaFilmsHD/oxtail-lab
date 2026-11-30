import json,gzip,time,datetime as dt,collections,re
from k import *
from mapg import game_of
P=json.load(gzip.open('cur_props.json.gz','rt')); L=json.load(gzip.open('lines_markets.json.gz','rt'))
B=json.load(gzip.open('box.json.gz','rt'))
vol=lambda m: float(m.get('volume_fp') or 0)
byg=collections.defaultdict(lambda: collections.defaultdict(list))
for t,m in list(L.items())+[(t,m) for t,m in P.items() if m['series']=='KXNBAPTS']:
    if m.get('src','/markets')!='/markets' or vol(m)<200: continue
    g=game_of(m['event_ticker'])
    if g: byg[g['id']][m['series']].append(t)
# scratch games: a PTS market settled scalar (player DNP after listing)
scr={gid for gid,d in byg.items() if any(P[t]['result']=='scalar' for t in d.get('KXNBAPTS',[]))}
print('games',len(byg),'scratch games',len(scr))
order=sorted(byg,key=lambda g:(g not in scr,-int(game_of(next(iter(byg[g].values()))[0].replace('',''))['date'][:10].replace('-','')) if False else 0))
order=sorted(byg,key=lambda g:(g not in scr, g),reverse=False)
def pick(d):
    out=[]
    gm=sorted(d.get('KXNBAGAME',[])); out+=gm[:1]
    for s in ('KXNBASPREAD','KXNBATOTAL'): out+=sorted(d.get(s,[]),key=lambda t:-vol(L[t]))[:2]
    pl=collections.defaultdict(list)
    for t in d.get('KXNBAPTS',[]): pl[t.rsplit('-',1)[0]].append(t)
    for k,v in pl.items(): out+=sorted(v,key=lambda t:-vol(P[t]))[:2]
    return out
C={}; n=0; t0=time.time()
for gid in order:
    tip=None
    for t in pick(byg[gid]):
        m=L.get(t) or P[t]
        if tip is None:
            g=game_of(m['event_ticker']); tip=int(dt.datetime.fromisoformat(g['date'].replace('Z','+00:00')).timestamp())
        try:
            r=get(f"/series/{m['series']}/markets/{t}/candlesticks",{'start_ts':tip-4*3600-300,'end_ts':tip+1200,'period_interval':1})
            C[t]={'gid':gid,'tip':tip,'m':[[c['end_period_ts'],(c.get('yes_bid') or {}).get('close_dollars'),(c.get('yes_ask') or {}).get('close_dollars')] for c in r.get('candlesticks') or []]}
        except Exception as e: print('err',t,e,flush=True)
        n+=1; time.sleep(0.28)
        if n%200==0: json.dump(C,gzip.open('lean_candles.json.gz','wt')); print(n,len({v['gid'] for v in C.values()}),int(time.time()-t0),flush=True)
json.dump(C,gzip.open('lean_candles.json.gz','wt')); print('done')
