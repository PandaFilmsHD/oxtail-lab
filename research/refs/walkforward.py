"""Walk-forward: crew tendencies from PRIOR seasons only, bet next season at -110.
python3 -I walkforward.py games_ref.csv"""
import sys
import numpy as np, pandas as pd
from scipy import stats
sys.path.insert(0, '/home/claude/oxtail-lab/research/refs')
from common import load

g = load(sys.argv[1])
g = g[(g.season >= 2009) & (g.season <= 2025) & g.referee.notna() & g.total_line.notna()].copy()
for m in ['pen', 'pyd', 'dpi', 'ohold', 'rtp', 'pf', 'dur_min', 'snaps', 'hmina_pen', 'pts_resid', 'ats_resid',
          'fav_ats_resid', 'passyd']:
    g[m + '_d'] = g[m] - g.groupby('season')[m].transform('mean')


def prior_z(df, col, s, k=16):
    """Ref's prior-seasons mean (all seasons < s), shrunk toward 0 with k pseudo-games, as z vs refs."""
    p = df[df.season < s].groupby('referee')[col].agg(['sum', 'count'])
    sh = p['sum'] / (p['count'] + k)
    return (sh - sh.mean()) / sh.std(), p['count']


def grade(sel):
    """sel: DataFrame with 'win' (1/0/nan push)."""
    w = sel.win.dropna()
    n = len(w)
    if n == 0:
        return dict(n=0)
    wp = w.mean()
    roi = (w * (1 + 100 / 110) - 1).mean()
    se = np.sqrt(wp * (1 - wp) / n)
    p = stats.binomtest(int(w.sum()), n, 0.5238).pvalue if n > 0 else np.nan
    return dict(n=n, win=round(wp, 4), roi=round(roi, 4), ci95=(round(wp - 1.96 * se, 3), round(wp + 1.96 * se, 3)),
                p_vs_breakeven=round(p, 3))


STRATS = {
    # name: (signal column, market, direction) direction +1 => high signal -> over/home/fav
    'tot_from_pts_resid': ('pts_resid_d', 'tot', +1),
    'tot_from_pen_over': ('pen_d', 'tot', +1),
    'tot_from_pen_under': ('pen_d', 'tot', -1),
    'tot_from_pyd_over': ('pyd_d', 'tot', +1),
    'tot_from_dpi_over': ('dpi_d', 'tot', +1),
    'tot_from_ohold_under': ('ohold_d', 'tot', -1),
    'tot_from_dur_under': ('dur_min_d', 'tot', -1),
    'tot_from_rtp_over': ('rtp_d', 'tot', +1),
    'tot_from_pf_over': ('pf_d', 'tot', +1),
    'ats_home_from_ats_resid': ('ats_resid_d', 'home', +1),
    'ats_away_when_home_flagged_more': ('hmina_pen_d', 'home', -1),
    'ats_fav_from_fav_resid': ('fav_ats_resid_d', 'fav', +1),
    'ats_dog_when_pen_heavy': ('pen_d', 'fav', -1),
}
rows, bets_all = [], []
for name, (col, mkt, sgn) in STRATS.items():
    for thr in [0.5, 1.0]:
        bets = []
        for s in range(2012, 2026):
            z, cnt = prior_z(g, col, s)
            cur = g[g.season == s].copy()
            cur['z'] = cur.referee.map(z)
            cur['cnt'] = cur.referee.map(cnt)
            cur = cur[(cur.cnt >= 16) & (cur.z.abs() >= thr)]
            side = np.sign(cur.z) * sgn
            if mkt == 'tot':
                cur['win'] = np.where(cur.pts_resid == 0, np.nan, ((cur.pts_resid > 0) == (side > 0)).astype(float))
            elif mkt == 'home':
                cur['win'] = np.where(cur.ats_resid == 0, np.nan, ((cur.ats_resid > 0) == (side > 0)).astype(float))
            else:
                cur = cur[cur.spread_line != 0]
                cur['win'] = np.where(cur.fav_ats_resid == 0, np.nan,
                                      ((cur.fav_ats_resid > 0) == (side.loc[cur.index] > 0)).astype(float))
            cur['strat'] = f'{name}@{thr}'
            bets.append(cur[['game_id', 'season', 'referee', 'z', 'win', 'strat']])
        b = pd.concat(bets)
        bets_all.append(b)
        r = dict(strat=name, thr=thr, **grade(b))
        for era, lo, hi in [('12-17', 2012, 2017), ('18-25', 2018, 2025)]:
            e = grade(b[(b.season >= lo) & (b.season <= hi)])
            r[f'{era}'] = f"{e.get('n')} {e.get('win')}"
        rows.append(r)
res = pd.DataFrame(rows)
pd.set_option('display.width', 250)
print(res.to_string())
res.to_csv('/home/claude/oxtail-lab/research/refs/walkforward.csv', index=False)
pd.concat(bets_all).to_csv('/home/claude/oxtail-lab/research/refs/walkforward_bets.csv.gz', index=False)

# Continuous check: does a crew's prior flag rate predict next-season points vs total at all? (game-level regression)
print('\nGame-level: next-season pts_resid / ats_resid on prior crew z (2012-2025)')
recs = []
for s in range(2012, 2026):
    cur = g[g.season == s].copy()
    for col in ['pen_d', 'pyd_d', 'dpi_d', 'ohold_d', 'dur_min_d', 'pts_resid_d', 'hmina_pen_d', 'ats_resid_d']:
        z, cnt = prior_z(g, col, s)
        cur['z_' + col] = cur.referee.map(z).where(cur.referee.map(cnt) >= 16)
    recs.append(cur)
R = pd.concat(recs)
for col in ['pen_d', 'pyd_d', 'dpi_d', 'ohold_d', 'dur_min_d', 'pts_resid_d', 'hmina_pen_d', 'ats_resid_d']:
    for y in ['pts_resid', 'ats_resid', 'pen', 'dur_min']:
        d = R.dropna(subset=['z_' + col, y])
        sl, ic, r, p, se = stats.linregress(d['z_' + col], d[y])
        print(f'{col:13s} -> {y:10s} n={len(d)} slope/1sd={sl:+.3f} p={p:.3f}')
