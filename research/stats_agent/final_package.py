"""Fit the recommended usage package as a simple multiplier on the model's projection, and score it out of sample.

Usage: python3 -I final_package.py <dataset parquet> <out json> [simple]

proj_new = proj_old * (1 + sum_i c_i * (f_i - m_i)) + sum_i a_i * (f_i - m_i)   (multiplier clipped to 0.75..1.30, result >= 0)
proj_old = baseline recipe (season avg, last 4, xFP with efficiency, Vegas, matchup) INCLUDING analyze.py's opportunity-trend
           multiplier (clip(1 + 0.4*(last-3 opps / season opps - 1), 0.9, 1.1)), so the gain is on top of what the model already does.
Features (all pregame): snap% last game, snap% last 3, target share season, target share last 3 minus season;
RBs also: carry share last 3, vacated carry share from the injury report (teammates listed Out/Doubtful), team red-zone plays per game.
Train 2019-2023, test 2024 and 2025; also leave-one-season-out. Prints the coefficients to paste into analyze.py / props_lab.py.
"""
import sys, json
import numpy as np, pandas as pd

D = pd.read_parquet(sys.argv[1]); OUT = sys.argv[2]
D = D.sort_values(["player_id", "season", "week"])
D["opps"] = D.tgt.fillna(0) + D.car.fillna(0)
g = D.groupby(["player_id", "season"]).opps
D["opp_avg"] = g.transform(lambda v: v.shift().expanding().mean()); D["opp_l3"] = g.transform(lambda v: v.shift().rolling(3, min_periods=1).mean())
D = D[(D.n_prior >= 3) & (D.week >= 4) & D.x_ntd_avg.notna() & D.it.notna()].copy()
D = D.replace([np.inf, -np.inf], np.nan)
k = D.position.map({"QB": 12, "RB": 16}).fillna(8); n = D.n_prior
eff = (1 + (D.ntd_act_avg / D.x_ntd_avg.clip(lower=0.1) - 1) * n / (n + k)).clip(0.75, 1.35)
D["xf"] = (0.5 * D.x_ntd_avg + 0.5 * D.x_ntd_l4) * eff + 0.5 * D.x_td_avg + 0.5 * D.x_td_l4
D["trend_mult"] = np.where(D.position == "QB", 1.0, np.clip(1 + 0.4 * (D.opp_l3 / D.opp_avg.replace(0, np.nan) - 1), 0.9, 1.1))
D["trend_mult"] = D.trend_mult.fillna(1.0)
for s in ("recyd", "rec", "rushyd"):
    D[f"xm_{s}"] = 0.5 * D[f"x_{s}_avg"] + 0.5 * D[f"x_{s}_l4"]
D["tsh_d3"] = D.tsh_l3 - D.tsh_avg
for c in ("pts", "recyd", "rec", "rushyd"):
    D[c] = D[c].fillna(0)
BASE = {"pts": lambda d: [d.pts_avg, d.pts_l4, d.xf, d.xf * (d.itr - 1), d.xf * d.mf],
        "recyd": lambda d: [d.recyd_avg, d.recyd_l4, d.x_recyd_avg, d.x_recyd_l4, d.xm_recyd * (d.itr - 1)],
        "rec": lambda d: [d.rec_avg, d.rec_l4, d.x_rec_avg, d.x_rec_l4, d.xm_rec * (d.itr - 1)],
        "rushyd": lambda d: [d.rushyd_avg, d.rushyd_l4, d.x_rushyd_avg, d.x_rushyd_l4, d.xm_rushyd * (d.itr - 1)]}
POS_T = {"pts": ["WR", "TE", "RB", "QB"], "recyd": ["WR", "TE", "RB"], "rec": ["WR", "TE", "RB"], "rushyd": ["RB", "QB"]}
FEATS = {"WR": ["snap_l1", "snap_l3", "tsh_avg", "tsh_d3"], "TE": ["snap_l1", "snap_l3", "tsh_avg", "tsh_d3"],
         "RB": ["snap_l1", "snap_l3", "tsh_avg", "tsh_d3", "csh_l3", "vac_csh", "rzp_avg"], "QB": ["snap_l1", "snap_l3"]}
if len(sys.argv) > 3 and sys.argv[3] == "simple":   # the version recommended for analyze.py: fewer, less collinear terms
    FEATS = {"WR": ["snap_l1", "tsh_avg"], "TE": ["snap_l1", "tsh_avg"], "RB": ["snap_l1", "tsh_avg", "csh_l3", "vac_csh"], "QB": ["snap_l1"]}


def X(d, t):
    return np.nan_to_num(np.column_stack(BASE[t](d) + [np.ones(len(d))]))


def fit(tr, t, feats):
    b = np.linalg.lstsq(X(tr, t), tr[t].values, rcond=None)[0]
    base = np.clip(X(tr, t) @ b, 0, None) * tr.trend_mult.values
    m = {f: float(tr[f].mean()) for f in feats}
    dd = [np.nan_to_num(tr[f].values - m[f]) for f in feats]
    Z = np.column_stack([base * x for x in dd] + dd)
    c = np.linalg.lstsq(Z, tr[t].values - base, rcond=None)[0]
    return b, m, c


def score(te, t, feats, b, m, c):
    base = np.clip(X(te, t) @ b, 0, None) * te.trend_mult.values
    dd = np.nan_to_num(np.column_stack([te[f].values - m[f] for f in feats]))
    k_ = len(feats)
    new = np.clip(base * np.clip(1 + dd @ c[:k_], 0.75, 1.30) + dd @ c[k_:], 0, None)
    y = te[t].values
    return np.abs(base - y).mean(), np.abs(new - y).mean()


res = {}
for t, poss in POS_T.items():
    for pos in poss:
        sub = D[D.position == pos]; feats = FEATS[pos]
        tr = sub[sub.season <= 2023]
        b, m, c = fit(tr, t, feats)
        r = {"coef": {f: [round(float(c[i]), 3), round(float(c[i + len(feats)]), 2)] for i, f in enumerate(feats)}, "means": {f: round(v, 3) for f, v in m.items()}}
        for y in (2024, 2025):
            eb, en = score(sub[sub.season == y], t, feats, b, m, c)
            r[f"mae_{y}"] = [round(eb, 3), round(en, 3), round(100 * (eb - en) / eb, 2)]
        lo = []
        for y in range(2019, 2026):
            b2, m2, c2 = fit(sub[sub.season != y], t, feats)
            eb, en = score(sub[sub.season == y], t, feats, b2, m2, c2)
            lo.append(100 * (eb - en) / eb)
        r["loso_pct"] = [round(x, 2) for x in lo]; r["loso_mean"] = round(float(np.mean(lo)), 2)
        b_all, m_all, c_all = fit(sub, t, feats)   # refit on all 2019-2025 for production use
        r["coef_all"] = {f: {"mult": round(float(c_all[i]), 3), "add": round(float(c_all[i + len(feats)]), 2)} for i, f in enumerate(feats)}; r["means_all"] = {f: round(v, 3) for f, v in m_all.items()}
        res[f"{t}|{pos}"] = r
        print(t, pos, r["mae_2024"], r["mae_2025"], "LOSO", r["loso_mean"], r["loso_pct"])
        print("   coef(all yrs):", r["coef_all"], "means:", r["means_all"])
# control: plain re-scaling of the baseline (no usage stats) -> shows the gain above is not just calibration
print("control: base*(1+c)+a only")
for t, poss in POS_T.items():
    for pos in poss:
        sub = D[D.position == pos]
        lo = []
        for y in range(2019, 2026):
            tr, te = sub[sub.season != y], sub[sub.season == y]
            b = np.linalg.lstsq(X(tr, t), tr[t].values, rcond=None)[0]
            bt = np.clip(X(tr, t) @ b, 0, None) * tr.trend_mult.values
            c = np.linalg.lstsq(np.column_stack([bt, np.ones(len(bt))]), tr[t].values - bt, rcond=None)[0]
            be = np.clip(X(te, t) @ b, 0, None) * te.trend_mult.values
            lo.append(100 * (np.abs(be - te[t].values).mean() - np.abs(np.clip(be * (1 + c[0]) + c[1], 0, None) - te[t].values).mean()) / np.abs(be - te[t].values).mean())
        res[f"{t}|{pos}"]["control_recal_loso_mean"] = round(float(np.mean(lo)), 2)
        print(t, pos, "recal-only LOSO", round(float(np.mean(lo)), 2))
json.dump(res, open(OUT, "w"), indent=1)
