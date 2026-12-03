"""Summarize mkt_bets.csv.gz: ROI with game-bootstrap CI, split halves.  python -I mkt_sum.py -> mkt_summary.json"""
import json, pathlib
import numpy as np, pandas as pd
HERE = pathlib.Path("/home/claude/oxtail-lab/research/wx_score")
B = pd.read_csv(HERE / "mkt_bets.csv.gz")
rng = np.random.default_rng(3)
OUT = {}


def summ(z):
    if len(z) < 5:
        return None
    p, s = z.pnl.values, z.stake.values
    bs = [p[i].sum() / s[i].sum() for i in (rng.integers(0, len(p), len(p)) for _ in range(1000))]
    h = {k: round(100 * g.pnl.sum() / g.stake.sum(), 1) for k, g in z.groupby("half")}
    return {"n": len(z), "win": round(100 * (z.pay > 0.5).mean(), 1), "px": round(z.c.mean(), 3), "roi": round(100 * p.sum() / s.sum(), 1),
            "ci": [round(100 * np.percentile(bs, 2.5), 1), round(100 * np.percentile(bs, 97.5), 1)], "halves": h, "nh": z.half.value_counts().to_dict()}


GR = ["all", "f_normal", "f_bad", "f_rain", "f_rainwind", "f_wind15", "f_snow", "f_cold"]
for when in ["h3_24", "d1_2"]:
    for g in GR:
        for mkt, rungs in (("total", [-7, -3, 0, 3, 6, 10]), ("spread", [None]), ("ml", [None])):
            for side in (["under", "over"] if mkt == "total" else ["fav", "dog"]):
                for r in rungs:
                    z = B[(B.when == when) & (B.mkt == mkt) & (B.side == side) & B[g]]
                    if r is not None:
                        z = z[z.rung == r]
                    z = z.drop_duplicates("gid")
                    s = summ(z)
                    if s:
                        OUT[f"{when}|{g}|{mkt}|{side}|{r}"] = s
# subsets for total under +3 in f_bad: by kalshi line band, dome visitor, home fav
for when in ["h3_24", "d1_2"]:
    z0 = B[(B.when == when) & (B.mkt == "total") & (B.side == "under") & (B.rung == 3)]
    for g in ["f_bad", "f_rain", "f_cold"]:
        for lab, m in (("line<=41", z0.kal_line <= 41), ("line41.5-45", (z0.kal_line > 41) & (z0.kal_line <= 45)), ("line>45", z0.kal_line > 45),
                       ("dome_vis", z0.dome_vis), ("outdoor_vis", ~z0.dome_vis)):
            s = summ(z0[z0[g] & m].drop_duplicates("gid"))
            if s:
                OUT[f"{when}|{g}|total_u3|{lab}"] = s
json.dump(OUT, open(HERE / "mkt_summary.json", "w"), indent=1)
for k, v in OUT.items():
    if v["n"] >= 8:
        print(f"{k:42s} n={v['n']:3d} win={v['win']:5.1f} px={v['px']:.2f} roi={v['roi']:+6.1f} ci={v['ci']} {v['halves']}")
