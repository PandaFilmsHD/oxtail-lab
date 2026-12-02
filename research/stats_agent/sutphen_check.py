"""Does the 'snap 60+ / routes 75+ / target share 18+' WR tier predict breakouts beyond what the model already sees?

Usage: python3 -I sutphen_check.py <dataset parquet>
1) Next-game residual: actual PPR - baseline projection (baseline fit leave-one-season-out), by tier flag.
2) Breakout: WRs averaging < 12 PPR through weeks 4-6 who hit the tier -> rest-of-season ppg and % reaching 14+ ppg,
   vs the same-ppg WRs who don't. Also the in-season proxy (snap 60+, target share 18+, no routes).
"""
import sys
import numpy as np, pandas as pd

D = pd.read_parquet(sys.argv[1])
D = D[(D.position == "WR") & (D.n_prior >= 3) & (D.week >= 4) & D.x_ntd_avg.notna() & D.it.notna()].copy()
n = D.n_prior
eff = (1 + (D.ntd_act_avg / D.x_ntd_avg.clip(lower=0.1) - 1) * n / (n + 8)).clip(0.75, 1.35)
D["xf"] = (0.5 * D.x_ntd_avg + 0.5 * D.x_ntd_l4) * eff + 0.5 * D.x_td_avg + 0.5 * D.x_td_l4
X = lambda d: np.nan_to_num(np.column_stack([d.pts_avg, d.pts_l4, d.xf, d.xf * (d.itr - 1), d.xf * d.mf, np.ones(len(d))]))
D["base"] = np.nan
for y in range(2019, 2026):
    tr, te = D.season != y, D.season == y
    b = np.linalg.lstsq(X(D[tr]), D.pts[tr], rcond=None)[0]
    D.loc[te, "base"] = X(D[te]) @ b
D["res"] = D.pts - D.base
D["tier"] = (D.snap_avg >= .6) & (D.route_pct_avg >= .75) & (D.tsh_avg >= .18)
D["tier_proxy"] = (D.snap_avg >= .6) & (D.tsh_avg >= .18)
D["routes_only"] = (D.route_pct_avg >= .75) & ~D.tier
print("1) next-game residual vs baseline (pts), WR weeks 4+, 2019-2025")
for f in ("tier", "tier_proxy", "routes_only"):
    g = D.groupby(f).agg(n=("res", "size"), mean_resid=("res", "mean"), mean_proj=("base", "mean"), mean_actual=("pts", "mean"))
    print(f); print(g.round(2).to_string())
# among tier players: does the flag still add when projection is low (the 'breakout' zone)?
lo = D[D.base < 12]
print("projection < 12 only:"); print(lo.groupby("tier").res.agg(["size", "mean"]).round(2).to_string())

print("\n2) breakout check at week 6 checkpoint (season-to-date through week 5 or 6)")
rows = []
for (pid, y), g in D.groupby(["player_id", "season"]):
    g = g.sort_values("week")
    cp = g[g.week.between(6, 7)].head(1)
    if cp.empty:
        continue
    c = cp.iloc[0]
    ros = g[g.week >= c.week]
    if len(ros) < 5 or c.pts_avg >= 12:
        continue
    rows.append(dict(tier=bool(c.tier), proxy=bool(c.tier_proxy), ppg_before=c.pts_avg, proj=c.base, ros=ros.pts.mean(), n=len(ros)))
B = pd.DataFrame(rows)
B["hit14"] = B.ros >= 14
B["beat_proj"] = B.ros - B.proj
for f in ("tier", "proxy"):
    print(B.groupby(f).agg(players=("ros", "size"), ppg_before=("ppg_before", "mean"), proj=("proj", "mean"), ros_ppg=("ros", "mean"),
                           pct_14plus=("hit14", "mean"), ros_minus_proj=("beat_proj", "mean")).round(2).to_string())

print("\n3) projection < 12, in-season proxy tier (snap 60+, tsh 18+) and pieces")
lo = D[D.base < 12]
for f, m in (("proxy tier", lo.tier_proxy), ("tsh 18+ only", lo.tsh_avg >= .18), ("snap 60+ only", lo.snap_avg >= .6),
             ("snap 60+ & tsh 15-18", (lo.snap_avg >= .6) & lo.tsh_avg.between(.15, .18)), ("routes 75+ & tsh 18+, snap<60", (lo.route_pct_avg >= .75) & (lo.tsh_avg >= .18) & (lo.snap_avg < .6))):
    print(f"{f:32s} n={int(m.sum()):5d} resid={lo.res[m].mean():+.2f}  (others {lo.res[~m].mean():+.2f})")
for y in range(2019, 2026):
    s = lo[lo.season == y]
    print(y, "tier resid", round(s.res[s.tier].mean(), 2), "n", int(s.tier.sum()))
