import json,numpy as np
res={}
for lid in('787523197','1389243593','512125845','395789116'):
    m=json.load(open(f'data/{lid}/model.json'));P={p['n']:p for p in m['players']}
    A=json.load(open(f'data/{lid}/proj_archive.json'));LU=json.load(open(f'data/{lid}/lineups.json'))
    pl=set((int(w),r[0]) for w,d in LU.items() if w!='_slots' for rows in d.values() for r in rows if r[3])
    R=[]
    for w in('11','12','13','14'):
        for n,v in A[w]['players'].items():
            p=P.get(n)
            if not p: continue
            a=(p.get('wk') or {}).get(str(w)) or (0. if (int(w),p['id']) in pl else None)
            if a is None or v[1] is None: continue
            v=v+[None]*4; R.append((int(w),n,p['pos'],v[0],v[1],v[2],v[3],a))
    for tw in(12,13,14):
        S={}
        for pos in('QB','RB','WR','TE'):
            X=np.array([(r[3],r[4],r[7]) for r in R if r[0]<tw and r[2]==pos]); b=min(np.arange(0,1.01,.05),key=lambda w_:np.abs(w_*X[:,0]+(1-w_)*X[:,1]-X[:,2]).mean()); S[pos]=(len(X)*b+10)/(len(X)+20)
        def mk(r,s,k2):
            b=s*r[3]+(1-s)*r[4]; o=[x for x in r[5:7] if x is not None]; return (k2*b+sum(o))/(k2+len(o))
        B={p:(lambda L:sum(L)/(len(L)+60))([r[7]-mk(r,S[p],2) for r in R if r[0]<tw and r[2]==p]) for p in S}
        te=[r for r in R if r[0]==tw]; y=np.array([r[7] for r in te])
        V={'now':[mk(r,S[r[2]],2)+B[r[2]] for r in te],'no bias':[mk(r,S[r[2]],2) for r in te],'no bias, ESPN x1 wt':[mk(r,S[r[2]],1) for r in te],'no bias,no model,2x':[mk(r,0,2) for r in te],'no bias,no model,1x':[mk(r,0,1) for r in te]}
        for k,v in V.items():
            v=np.array(v); e=np.abs(v-y); ok=n=0
            for i in range(len(te)):
                for j in range(i+1,len(te)):
                    f=lambda q:q[2]=='QB'
                    if f(te[i])==f(te[j]) and abs(v[i]-v[j])<=3 and y[i]!=y[j] and v[i]!=v[j]: n+=1; ok+=(v[i]>v[j])==(y[i]>y[j])
            res.setdefault(k,{})[lid[:3],tw]=(e.mean(),((v-y)**2).mean()**.5,100*ok/n)
for k,d in res.items(): print(f"{k:24s}",'MAE',round(np.mean([x[0] for x in d.values()]),3),'RMSE',round(np.mean([x[1] for x in d.values()]),3),'startsit',round(np.mean([x[2] for x in d.values()]),2),'by wk',[round(np.mean([x[0] for (l,w),x in d.items() if w==tw]),3) for tw in(12,13,14)],'better lg-wks than now',sum(d[q][0]<res['now'][q][0] for q in d),'/12')
