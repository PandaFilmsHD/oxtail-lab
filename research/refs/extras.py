"""Extra angles: props proxies, rookie refs, refs x weather, playoffs.
python3 -I extras.py games_ref.csv"""
import sys
import numpy as np, pandas as pd
from scipy import stats
sys.path.insert(0, '/home/claude/oxtail-lab/research/refs')
from common import load

g = load(sys.argv[1])
g = g[(g.season >= 2009) & (g.season <= 2025) & g.referee.notna() & g.total_line.notna()].copy()
for m in ['rtp', 'dpi', 'ohold', 'pen', 'passyd', 'rushyd', 'passatt', 'rushatt', 'pf', 'dhold']:
    g[m + '_d'] = g[m] - g.groupby('season')[m].transform('mean')


def prior_z(df, col, s, k=16):
    p = df[df.season < s].groupby('referee')[col].agg(['sum', 'count'])
    sh = p['sum'] / (p['count'] + k)
    return (sh - sh.mean()) / sh.std(), p['count']


def rec(x):
    x = x.dropna()
    return f'{int(x.sum())}-{int(len(x) - x.sum())} ({x.mean():.1%})' if len(x) else '-'


print('Props proxies: prior crew z -> next-season game totals (yards both teams), 2012-2025')
recs = []
for s in range(2012, 2026):
    cur = g[g.season == s].copy()
    for col in ['rtp_d', 'dpi_d', 'ohold_d', 'pen_d', 'pf_d', 'dhold_d', 'passyd_d', 'rushyd_d']:
        z, cnt = prior_z(g, col, s)
        cur['z_' + col] = cur.referee.map(z).where(cur.referee.map(cnt) >= 16)
    recs.append(cur)
R = pd.concat(recs)
for col, y in [('rtp_d', 'passyd'), ('dpi_d', 'passyd'), ('dhold_d', 'passyd'), ('pen_d', 'passyd'),
               ('ohold_d', 'rushyd'), ('pen_d', 'rushyd'), ('passyd_d', 'passyd'), ('rushyd_d', 'rushyd'),
               ('ohold_d', 'rushatt'), ('dpi_d', 'passatt')]:
    d = R.dropna(subset=['z_' + col, y])
    d = d.assign(yd=d[y] - d.groupby('season')[y].transform('mean'))
    sl, ic, r, p, se = stats.linregress(d['z_' + col], d.yd)
    print(f'  {col:10s} -> {y:8s} n={len(d)} per 1sd crew: {sl:+.2f} (95% +/- {1.96 * se:.2f}) p={p:.2f}')

print('\nRookie referees (first season as referee in data) vs market:')
first = g.groupby('referee').season.min()
g['rookie'] = g.season == g.referee.map(first)
rk = g[g.rookie & (g.season >= 2010)]
print('  n games', len(rk), ' over', rec(rk.over), ' home ATS', rec(rk.hcover), ' fav ATS', rec(rk.fav_cover),
      ' pen/g vs league', round(rk.pen_d.mean(), 2))
print('\nPlayoffs (assigned refs are top-graded):')
po = g[g.game_type != 'REG']
print('  n', len(po), ' over', rec(po.over), ' home ATS', rec(po.hcover), ' fav ATS', rec(po.fav_cover))

print('\nRefs x weather: high-flag crews (prior pen z>=0.5) in wind>=15 or temp<=32, outdoors:')
R['bad_wx'] = (R.roof == 'outdoors') & ((R.wind >= 15) | (R.temp <= 32))
for lab, sel in [('heavy crew, bad wx', (R['z_pen_d'] >= 0.5) & R.bad_wx),
                 ('light crew, bad wx', (R['z_pen_d'] <= -0.5) & R.bad_wx),
                 ('all bad wx', R.bad_wx)]:
    d = R[sel]
    print(f'  {lab}: n={len(d)} over {rec(d.over)}')

print('\nGame-level (same game) correlation, for intuition only (not bettable - flags known only after):')
for c in ['pen', 'pyd', 'dpi', 'snaps', 'dur_min']:
    d = g.dropna(subset=[c, 'pts_resid'])
    print(f'  corr({c}, points vs total) = {stats.pearsonr(d[c], d.pts_resid)[0]:+.3f}')
