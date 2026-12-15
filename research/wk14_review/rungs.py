import gzip,json,math,sys,collections
sys.path.insert(0,'scripts')
import kalshi_backtest as kb
from props_lab import LOC,ROOF
M=json.load(gzip.open('data/kalshi_hist/markets.json.gz','rt'));C=json.load(gzip.open('data/kalshi_hist/candles.json.gz','rt'))
FC=json.load(open('research/wx_ctx/fc_prevruns.json'))
ev=collections.defaultdict(list)
for t,m in M.items():
    if m['series']=='KXNFLTOTAL' and t in C and m.get('result') in('yes','no') and m.get('floor_strike') is not None: ev[m['event_ticker']].append(t)
T=set(LOC)|set(ROOF)
def home(e):
    s=e.split('-')[1][7:]
    for a,b in kb.FIX.items(): s=s.replace(a,b)
    for n in(2,3):
        if s[-n:] in T:return s[-n:]
def q(t,w):
    best=None
    for r in (C[t].get('h') or [])+(C[t].get('d') or []):
        b,a=kb.f(r[1]),kb.f(r[2])
        if r[0]<=w and b and a and 0<b<a<1 and (best is None or r[0]>best[0]): best=r
    if not best or w-best[0]>30*3600:return None
    b,a=kb.f(best[1]),kb.f(best[2]); return (b,a) if a-b<=.08 else None
def cost(c):
    n=max(1,round(25/c)); return c+math.ceil(7*n*c*(1-c)-1e-9)/100/n
R=collections.defaultdict(list)
for e,ts in ev.items():
    h=home(e)
    if not h or h not in LOC or h in ROOF: continue
    k=kb.kickoff(M[ts[0]]); F=FC.get(f'{h}|{int(k)}') or {}
    sea='25' if e.split('-')[1][:2]=='25' or e.split('-')[1][2:5]=='JAN' and e.split('-')[1][:2]=='26' or e.split('-')[1][2:5]=='FEB' else '26'
    for L in(24,48):
        w=F.get(str(L//24))
        if not w or w['wind'] is None: continue
        qual=not w['snow'] and (w['wind']>=10 or (w['rain'] or 0)>=40)
        Q={t:q(t,k-L*3600) for t in ts}; Q={t:v for t,v in Q.items() if v}
        if len(Q)<2: continue
        tl=min(Q,key=lambda t:abs(sum(Q[t])/2-.5)); ln=M[tl]['floor_strike']
        if abs(sum(Q[tl])/2-.5)>.12: continue
        for off in(-9,-6,-3,0,3,6):
            t=min(Q,key=lambda t:abs(M[t]['floor_strike']-ln-off))
            if abs(M[t]['floor_strike']-ln-off)>1.5: continue
            c=1-Q[t][0]; 
            if not .05<c<.95: continue
            R[(qual,L,off)].append((e,sea,c,cost(c),M[t]['result']=='no'))
print(len(ev))
for k,v in sorted(R.items()):
    def roi(v): return 100*sum((w-c) for *_,c,w in v)/max(1e-9,sum(c for *_,c,w in v))
    print(k,len(v),'px',round(sum(x[2] for x in v)/len(v),3),'hit',round(sum(x[4] for x in v)/len(v),3),'ROI',round(roi(v),1),'25:',round(roi([x for x in v if x[1]=='25']),1),'26:',round(roi([x for x in v if x[1]=='26']),1))
json.dump({str(k):v for k,v in R.items()},open('/tmp/rungs.json','w'))
