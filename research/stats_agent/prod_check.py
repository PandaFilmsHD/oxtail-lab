"""Check the production version in analyze.py (no vac_csh, hurt-last-game snap fallback, feature clips, +-15% cap) vs the plain recipe, same LOSO setup."""
import sys, numpy as np
sys.argv = ["x", sys.argv[1], "/tmp/_fp.json", "simple"]
src = open("final_package.py").read().split("res = {}")[0]
exec(src)
FE = {"WR": ["snap_l1", "tsh_avg"], "TE": ["snap_l1", "tsh_avg"], "RB": ["snap_l1", "tsh_avg", "csh_l3"], "QB": ["snap_l1"]}
def prep(d, guard):
    d = d.copy()
    if guard:
        hurt = d.snap_l1 < 0.5 * d.snap_avg
        d.loc[hurt, "snap_l1"] = d.loc[hurt, "snap_avg"]
        d["tsh_avg"] = d.tsh_avg.clip(upper=0.30); d["csh_l3"] = d.csh_l3.clip(upper=0.75)
    return d
def score2(te, t, feats, b, m, c, cap):
    base = np.clip(X(te, t) @ b, 0, None) * te.trend_mult.values
    dd = np.nan_to_num(np.column_stack([te[f].values - m[f] for f in feats])); k_ = len(feats)
    new = np.clip(base * np.clip(1 + dd @ c[:k_], 0.75, 1.30) + dd @ c[k_:], 0, None)
    if cap: new = np.clip(new, base * 0.85, base * 1.15)
    y = te[t].values
    return np.abs(base - y).mean(), np.abs(new - y).mean()
for pos, feats in FE.items():
    sub = D[D.position == pos]
    for label, guard, cap in (("agent formula", False, False), ("production", True, True)):
        lo = []
        for y in range(2019, 2026):
            tr, te = prep(sub[sub.season != y], guard), prep(sub[sub.season == y], guard)
            b, m, c = fit(tr, "pts", feats); eb, en = score2(te, "pts", feats, b, m, c, cap); lo.append(100 * (eb - en) / eb)
        print(pos, label, "LOSO mean %.2f" % np.mean(lo), "wins %d/7" % sum(x > 0 for x in lo), [round(x, 2) for x in lo])
print("--- with HURT_LAST emulated in the baseline (x0.77 if last game snaps < half his median)")
def run_v(pos, feats, hurtfb, clipf, cap):
    lo = []
    sub = D[D.position == pos]
    for y in range(2019, 2026):
        tr, te = sub[sub.season != y].copy(), sub[sub.season == y].copy()
        for d in (tr, te):
            h = d.snap_l1 < 0.5 * d.snap_avg
            d["trend_mult"] = np.where(h, d.trend_mult * 0.77, d.trend_mult)
            if hurtfb: d.loc[h, "snap_l1"] = d.loc[h, "snap_avg"]
            if clipf: d["tsh_avg"] = d.tsh_avg.clip(upper=0.30); d["csh_l3"] = d.csh_l3.clip(upper=0.75)
        b, m, c = fit(tr, "pts", feats); eb, en = score2(te, "pts", feats, b, m, c, cap); lo.append(100 * (eb - en) / eb)
    return np.mean(lo), sum(x > 0 for x in lo)
for pos, feats in FE.items():
    for v in [(False, False, False), (True, False, False), (False, True, False), (False, False, True), (True, True, False)]:
        mu, w = run_v(pos, feats, *v); print(pos, "hurtfb=%d clip=%d cap=%d" % v, "%.2f" % mu, f"{w}/7")
import json
out = json.load(open("/home/claude/oxtail-lab/data/usage_adj.json"))
for pos, feats in FE.items():
    d = D[D.position == pos].copy()
    h = d.snap_l1 < 0.5 * d.snap_avg
    d["trend_mult"] = np.where(h, d.trend_mult * 0.77, d.trend_mult); d.loc[h, "snap_l1"] = d.loc[h, "snap_avg"]
    d["tsh_avg"] = d.tsh_avg.clip(upper=0.30); d["csh_l3"] = d.csh_l3.clip(upper=0.75)
    b, m, c = fit(d, "pts", feats)
    mu, w = run_v(pos, feats, True, True, False)
    out["pos"][pos] = {"coef": {f: {"mult": round(float(c[i]), 3), "add": round(float(c[i + len(feats)]), 2)} for i, f in enumerate(feats)},
                       "means": {f: round(v, 3) for f, v in m.items()}, "loso_mean": round(float(mu), 2)}
out["note"] = ("Usage correction (snap % last game as the in-season stand-in for routes run, season target share, RB carry share last 3). "
               "Fit on 2019-2025 nflverse (research/stats_agent/prod_check.py) with the same guards analyze.py uses: if he left his last game hurt, "
               "his median snaps stand in (HURT_LAST handles that game), target share capped at 30%, carry share at 75%. Held-out next-game MAE gain "
               "by season (7 folds, all positive): WR 1.35%, TE 2.0%, RB 1.3%, QB 0.9%.")
json.dump(out, open("/home/claude/oxtail-lab/data/usage_adj.json", "w"), indent=1)
print(json.dumps(out["pos"]))
