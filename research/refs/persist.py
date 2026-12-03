"""Persistence of crew tendencies: prior-seasons ref mean vs next-season ref mean.
python3 -I persist.py games_ref.csv"""
import sys, json
import numpy as np, pandas as pd
from scipy import stats
sys.path.insert(0, '/home/claude/oxtail-lab/research/refs')
from common import load, METRICS

g = load(sys.argv[1])
g = g[(g.season >= 2009) & (g.season <= 2025) & g.referee.notna()].copy()
# season-demean so league-wide rule changes (e.g. 2018 RTP emphasis) don't create fake persistence
for m in METRICS:
    g[m + '_d'] = g[m] - g.groupby('season')[m].transform('mean')

out = {}
for m in METRICS:
    c = m + '_d'
    sub = g.dropna(subset=[c])
    if sub.season.nunique() < 4:
        continue
    rs = sub.groupby(['referee', 'season'])[c].agg(['mean', 'count']).reset_index()
    pairs = []
    for s in range(sub.season.min() + 1, 2026):
        cur = rs[(rs.season == s) & (rs['count'] >= 8)]
        pri = sub[(sub.season < s) & (sub.season >= s - 3)].groupby('referee')[c].agg(['mean', 'count'])
        pri = pri[pri['count'] >= 12]
        j = cur.merge(pri, left_on='referee', right_index=True, suffixes=('', '_p'))
        for _, r in j.iterrows():
            pairs.append((s, r['mean_p'], r['mean']))
    p = pd.DataFrame(pairs, columns=['s', 'prior', 'next'])
    r, pv = stats.pearsonr(p.prior, p.next)
    # also within-season split-half reliability (odd vs even games), Spearman-Brown
    sh = []
    for (ref, s), d in sub.sort_values('gameday').groupby(['referee', 'season']):
        if len(d) >= 10:
            sh.append((d[c].iloc[::2].mean(), d[c].iloc[1::2].mean()))
    sh = np.array(sh)
    rh = stats.pearsonr(sh[:, 0], sh[:, 1])[0]
    # slope of next on prior (how much of the prior deviation carries over)
    slope = np.polyfit(p.prior, p.next, 1)[0]
    pe = p[p.s >= 2018]
    r18 = stats.pearsonr(pe.prior, pe.next)[0] if len(pe) > 10 else np.nan
    out[m] = dict(n_pairs=len(p), r=round(r, 3), p=float(f'{pv:.2g}'), slope=round(slope, 3),
                  r_2018plus=round(r18, 3), split_half_r=round(rh, 3),
                  sd_ref_season=round(rs[rs['count'] >= 8]['mean'].std(), 3))
res = pd.DataFrame(out).T
print(res.to_string())
res.to_csv('/home/claude/oxtail-lab/research/refs/persistence.csv')
