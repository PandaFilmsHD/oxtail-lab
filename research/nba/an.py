import json, gzip, math, random, collections, datetime as dt, bisect, re
from mapg import game_of
P=json.load(gzip.open('cur_props.json.gz','rt')); L=json.load(gzip.open('lines_markets.json.gz','rt'))
C=json.load(gzip.open('cur_candles.json.gz','rt')); B=json.load(gzip.open('box.json.gz','rt'))
G={g['id']:g for g in json.load(open('espn_games.json'))}
M={**{t:m for t,m in L.items() if m.get('src')=='/markets'},**{t:m for t,m in P.items() if m['series'] in('KXNBAPTS','KXNBAREB')}}
f=lambda x: float(x) if x not in (None,'') else None
def quote(rows,t,maxage=3*3600):
    # last candle with end<=t ; returns bid,ask (dollars)
    if not rows: return None
    ts=[r[0] for r in rows]; i=bisect.bisect_right(ts,t)-1
    if i<0: return None
    r=rows[i]
    if t-r[0]>maxage: return None
    b,a=f(r[1]),f(r[2])
    if b is None or a is None or b<=0 or a>=1 or a-b>0.08: return None
    return b,a
def outcome(m):
    if m['result']=='yes': return 1.0
    if m['result']=='no': return 0.0
    return None
def fee(p,C): return math.ceil(7*C*p*(1-p))/100
def bet(price,win):
    C=math.floor(25/price); cost=C*price+fee(price,C); return (C*win-cost)/cost
def boot(rows,n=1000):
    # rows: (game, roi)
    byg=collections.defaultdict(list)
    for g,r in rows: byg[g].append(r)
    ks=list(byg); out=[]
    for _ in range(n):
        s=[];
        for k in random.choices(ks,k=len(ks)): s+=byg[k]
        out.append(sum(s)/len(s))
    out.sort(); return out[int(.05*n)],out[int(.95*n)]
def summ(name,rows):
    if not rows: print(f'{name:38s} n=0'); return
    rows.sort(key=lambda x:x[2]); h=len(rows)//2
    roi=sum(r[1] for r in rows)/len(rows); lo,hi=boot([(r[0],r[1]) for r in rows])
    h1=sum(r[1] for r in rows[:h])/max(h,1); h2=sum(r[1] for r in rows[h:])/max(len(rows)-h,1)
    print(f'{name:38s} n={len(rows):5d} games={len({r[0] for r in rows}):4d} ROI={roi*100:6.1f}% CI=[{lo*100:6.1f},{hi*100:6.1f}] halves={h1*100:6.1f}/{h2*100:6.1f}')
    return roi
