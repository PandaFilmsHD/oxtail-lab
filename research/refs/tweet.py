"""The tweet: Cheffers road teams on TNF ATS 14-3. Plus data-mining math.
python3 -I tweet.py games_ref.csv"""
import sys
import numpy as np, pandas as pd
from scipy import stats
sys.path.insert(0, '/home/claude/oxtail-lab/research/refs')
from common import load

g = load(sys.argv[1])
g = g[g.referee.notna() & g.spread_line.notna() & g.result.notna()].copy()
g['acover'] = 1 - g.hcover


def rec(x):
    x = x.dropna()
    return f'{int(x.sum())}-{int(len(x) - x.sum())} ({x.mean():.1%})' if len(x) else '-'


c = g[g.referee == 'Carl Cheffers']
print('Cheffers games with lines:', len(c), c.season.min(), '-', c.season.max())
t = c[c.tnf]
print('\nCheffers TNF games:')
print(t[['season', 'week', 'away_team', 'home_team', 'spread_line', 'result', 'acover', 'total', 'total_line']].to_string())
for lo in [2006, 2009, 2012, 2014, 2016, 2018]:
    tt = t[t.season >= lo]
    print(f'TNF since {lo}: road ATS {rec(tt.acover)}  over {rec(tt.over)}')
print('\nCheffers overall: home ATS', rec(c.hcover), ' road ATS', rec(c.acover), ' over', rec(c.over),
      ' fav ATS', rec(c.fav_cover))
for lab, s in [('TNF', c.tnf), ('primetime', c.primetime), ('Sunday day', ~c.primetime)]:
    cc = c[s]
    print(f'Cheffers {lab}: n={len(cc)} road ATS {rec(cc.acover)} over {rec(cc.over)} fav ATS {rec(cc.fav_cover)}')
for s in sorted(c.season.unique()):
    cc = c[c.season == s]
    print(s, 'road ATS', rec(cc.acover), 'over', rec(cc.over))

L = g[g.tnf & (g.season >= 2009)]
print('\nBase rate: all TNF road ATS since 2009', rec(L.acover), ' all games road ATS', rec(g[g.season >= 2009].acover))

# ---- multiple comparisons: how many ref x situation x side slices exist; how many look like 14-3?
gg = g[g.season >= 2009].copy()
gg['slot'] = np.select([gg.tnf, gg.weekday == 'Monday', (gg.weekday == 'Sunday') & (gg.ghour >= 19),
                        gg.game_type != 'REG', gg.weekday == 'Saturday'],
                       ['TNF', 'MNF', 'SNF', 'POST', 'SAT'], 'SUNDAY_DAY')
gg['div'] = np.where(gg.div_game == 1, 'div', 'nondiv')
gg['favside'] = np.where(gg.spread_line > 0, 'homefav', np.where(gg.spread_line < 0, 'roadfav', 'pk'))
outcomes = {'road_ATS': gg.acover, 'home_ATS': gg.hcover, 'over': gg.over, 'under': 1 - gg.over,
            'fav_ATS': gg.fav_cover, 'dog_ATS': 1 - gg.fav_cover}
splits = ['slot', 'div', 'favside', 'roof']


def slices(df):
    out = []
    refs = df.referee.unique()
    for ref in refs:
        d = df[df.referee == ref]
        groups = [('all', d)]
        for sp in splits:
            for v, dd in d.groupby(sp):
                groups.append((f'{sp}={v}', dd))
        for sp1 in ['slot']:
            for sp2 in ['favside', 'div']:
                for (v1, v2), dd in d.groupby([sp1, sp2]):
                    groups.append((f'{sp1}={v1}&{sp2}={v2}', dd))
        for lab, dd in groups:
            for o, ser in outcomes.items():
                x = ser.loc[dd.index].dropna()
                if len(x) >= 10:
                    out.append((ref, lab, o, len(x), x.sum()))
    return pd.DataFrame(out, columns=['ref', 'slice', 'outcome', 'n', 'w'])


S = slices(gg)
S['pct'] = S.w / S.n
S['p1'] = stats.binom.sf(S.w - 1, S.n, 0.5)
thr_p = stats.binom.sf(13, 17, 0.5)
print(f'\nSlices with n>=10 (ref x {{all, slot, div, fav side, roof, slot x side, slot x div}} x 6 bet types): {len(S)}')
print(f'One-sided p of 14-3 at 50%: {thr_p:.4f}')
print('Real slices at least as extreme as 14-3 (p<=that):', (S.p1 <= thr_p).sum())
print('Expected under pure chance (sum over slices of P(as extreme)):', None)
# Null simulation: shuffle outcomes as fair coins, same slice structure
rng = np.random.default_rng(0)
cnts = []
base = gg.copy()
for it in range(200):
    for o in ['acover', 'over', 'fav_cover']:
        pass
    sim = base.copy()
    h = rng.integers(0, 2, len(sim)).astype(float)
    ov = rng.integers(0, 2, len(sim)).astype(float)
    fv = rng.integers(0, 2, len(sim)).astype(float)
    sim_out = {'road_ATS': pd.Series(1 - h, sim.index), 'home_ATS': pd.Series(h, sim.index),
               'over': pd.Series(ov, sim.index), 'under': pd.Series(1 - ov, sim.index),
               'fav_ATS': pd.Series(fv, sim.index), 'dog_ATS': pd.Series(1 - fv, sim.index)}
    # keep push / missing pattern
    for k, src in [('road_ATS', gg.acover), ('home_ATS', gg.hcover), ('over', gg.over), ('under', gg.over),
                   ('fav_ATS', gg.fav_cover), ('dog_ATS', gg.fav_cover)]:
        sim_out[k][src.isna()] = np.nan
    outcomes_bak = outcomes
    outcomes = sim_out
    Sm = slices(sim)
    outcomes = outcomes_bak
    pm = stats.binom.sf(Sm.w - 1, Sm.n, 0.5)
    cnts.append(((pm <= thr_p).sum(), pm.min()))
    if it >= 39:
        break
cnts = np.array(cnts)
print(f'Null sims ({len(cnts)}): mean # slices as extreme as 14-3 = {cnts[:, 0].mean():.1f}, '
      f'P(at least one) = {(cnts[:, 0] > 0).mean():.2f}, median min-p = {np.median(cnts[:, 1]):.5f}')
S.sort_values('p1').head(25).to_csv('/home/claude/oxtail-lab/research/refs/top_slices.csv', index=False)
print(S.sort_values('p1').head(15).to_string())

# ---- out-of-sample test of slice mining: mine 2009-2017, bet 2018-2025
A = slices(gg[gg.season <= 2017])
A['p1'] = stats.binom.sf(A.w - 1, A.n, 0.5)
B = slices(gg[gg.season >= 2018]).rename(columns={'n': 'n2', 'w': 'w2'})
for pthr in [0.05, 0.01]:
    hot = A[(A.p1 <= pthr) & (A.n >= 12)].merge(B, on=['ref', 'slice', 'outcome'])
    if len(hot):
        print(f'Slices mined 2009-17 at p<={pthr}: {len(hot)}; same slice 2018-25: '
              f'{int(hot.w2.sum())}-{int((hot.n2 - hot.w2).sum())} ({hot.w2.sum() / hot.n2.sum():.1%})')
