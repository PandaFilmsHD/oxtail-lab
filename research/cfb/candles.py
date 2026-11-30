import gzip,json,datetime as dt,requests,time,pathlib,threading
from concurrent.futures import ThreadPoolExecutor
API="https://api.elections.kalshi.com/trade-api/v2"
M=json.load(gzip.open('data/kalshi_hist_cfb/markets.json.gz','rt'))
sel=json.load(open('research/cfb/sel.json'))
cp=pathlib.Path('research/cfb/candles.json.gz')
C=json.load(gzip.open(cp,'rt')) if cp.exists() else {}
ts=lambda s:int(dt.datetime.fromisoformat(s.replace('Z','+00:00')).timestamp())
lock=threading.Lock(); last=[0.0]
def get(path,params,tries=8,gap=0.3):
    for i in range(tries):
        with lock:
            w=last[0]+gap-time.time()
            if w>0: time.sleep(w)
            last[0]=time.time()
        try: r=requests.get(API+path,params=params,timeout=40)
        except Exception: time.sleep(2); continue
        if r.status_code==429 or r.status_code>=500: print('429',path[:30],flush=True) if r.status_code==429 else None; time.sleep(3+2*i); continue
        if r.status_code==400: raise RuntimeError('400 '+r.text[:80])
        r.raise_for_status(); return r.json()
    raise RuntimeError('fail')
def rows(cs):
    out=[]
    for c in cs or []:
        yb,ya,pr=c.get('yes_bid') or {},c.get('yes_ask') or {},c.get('price') or {}
        p=lambda d:d.get('close_dollars') if d.get('close_dollars') is not None else d.get('close')
        out.append([c.get('end_period_ts'),p(yb),p(ya),p(pr),c.get('volume_fp') or c.get('volume'),c.get('open_interest_fp') or c.get('open_interest')])
    return out
H=40*3600
import collections as _c
_rk={};_cn=_c.Counter()
for t in sel:
    _e=M[t]['event_ticker']; _rk[t]=_cn[_e]; _cn[_e]+=1
live=sorted([t for t in sel if t not in C and M[t]['src']=='/markets' and _rk[t]<3],key=lambda t:M[t]['close_time'])
grps=[];cur=[]
for t in live:
    if cur and (len(cur)>=10 or ts(M[t]['close_time'])-ts(M[cur[0]]['close_time'])>4*3600): grps.append(cur);cur=[]
    cur.append(t)
if cur: grps.append(cur)
for gi,g in enumerate(grps):
    if gi%20==0: print('grp',gi,len(grps),len(C),flush=True); json.dump(C,gzip.open(cp,'wt'))
    e=max(ts(M[t]['close_time']) for t in g); s=min(ts(M[t]['close_time']) for t in g)-H
    try:
        j=get('/markets/candlesticks',{'market_tickers':','.join(g),'start_ts':s,'end_ts':e,'period_interval':60},gap=0.6)
        for mk in j.get('markets') or []:
            t=mk.get('market_ticker') or mk.get('ticker')
            if t in g:
                ce=ts(M[t]['close_time']); C[t]={'h':[r for r in rows(mk.get('candlesticks')) if r[0] and r[0]>=ce-H]}
    except Exception as ex: print("batch err",str(ex)[:80],flush=True)
print('live done',len(C),flush=True)
json.dump(C,gzip.open(cp,'wt'))
rank={t:i%4 for i,t in enumerate(sel)}
import collections
rk={};cnt=collections.Counter()
for t in sel:
    e=M[t]['event_ticker']; rk[t]=cnt[e]; cnt[e]+=1
arch=sorted([t for t in sel if t not in C and M[t]['src']!='/markets'],key=lambda t:rk[t])
print('arch todo',len(arch),flush=True)
def one(t):
    e=ts(M[t]['close_time'])
    try: return t,{'h':rows(get(f'/historical/markets/{t}/candlesticks',{'start_ts':e-H,'end_ts':e,'period_interval':60}).get('candlesticks'))}
    except Exception as ex: return t,{'err':str(ex)[:100]}
with ThreadPoolExecutor(2) as ex:
    for i,(t,r) in enumerate(ex.map(one,arch)):
        C[t]=r
        if i%300==299: json.dump(C,gzip.open(cp,'wt')); print('arch',i+1,len(arch),flush=True)
json.dump(C,gzip.open(cp,'wt')); print('ALL DONE',len(C),flush=True)
