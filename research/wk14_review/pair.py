import re,math
src=open('research/wk14_review/rungs.py').read().split("R=collections")[0]
exec(src)
Phi=lambda z:.5*(1+math.erf(z/math.sqrt(2)))
import statistics as st
for L in(24,36,48):
  rows=[]; nq=[]
  for e,ts in ev.items():
    h=home(e)
    if not h or h not in LOC or h in ROOF: continue
    k=kb.kickoff(M[ts[0]]); F=FC.get(f'{h}|{int(k)}') or {}
    s=e.split('-')[1]; sea='26' if s[:2]=='26' and s[2:5] not in('JAN','FEB') else '25'
    w=F.get(str(math.ceil(L/24)))
    if not w or w['wind'] is None: continue
    rain=(w['rain'] or 0)>=40
    qual=not w['snow'] and (w['wind']>=10 or rain)
    sh=(-2.44 if w['wind']>=15 else -1.42 if w['wind']>=10 else 0)
    if rain: sh=min(sh,-3.63)
    Q={t:q(t,k-L*3600) for t in ts}; Q={t:v for t,v in Q.items() if v and v[1]-v[0]<=.03+1e-9}
    if len(Q)<2: continue
    tl=min(Q,key=lambda t:abs(sum(Q[t])/2-.5)); ln=M[tl]['floor_strike']; mid=sum(Q[tl])/2
    if abs(mid-.5)>.12: continue
    SD=13.3; from_=ln+SD*(st.NormalDist().inv_cdf(mid))
    c_ang=min(Q,key=lambda t:abs(M[t]['floor_strike']-ln-3))
    def b(t):
        c=1-Q[t][0]; return (c,cost(c),M[t]['result']=='no')
    if qual:
        old=[(Phi((M[t]['floor_strike']-(from_+sh))/SD)-(1-Q[t][0]),t) for t in Q if .35<=1-Q[t][0]<=.67]
        if not old or abs(M[c_ang]['floor_strike']-ln-3)>1.5: continue
        rows.append((sea,b(max(old)[1]),b(c_ang)))
    else:
        rows_=b(tl); nq.append((sea,rows_))
  for sea in('25','26','all'):
    r=[x for x in rows if sea in(x[0],'all')]
    for i,n in((1,'max edge rung (now)'),(2,'+3 rung')):
        v=[(x[i][2]-x[i][1])/x[i][1] for x in r]; print(L,sea,n,len(v),'px',round(st.mean(x[i][0] for x in r),3),'ROI',round(100*st.mean(v),1),'sd',round(st.stdev(v),2),'growth 2%',round(1e4*st.mean(math.log(1+.02*z) for z in v),1),'hit',round(st.mean(x[i][2] for x in r),3))
    v=[(x[1][2]-x[1][1])/x[1][1] for x in nq if sea in(x[0],'all')]; print(L,sea,'NONQUAL under at line',len(v),round(100*st.mean(v),1),'se',round(100*st.stdev(v)/len(v)**.5,1))
