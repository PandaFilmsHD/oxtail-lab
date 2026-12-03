"""Evaluate receiver rules on the Kalshi quote table (quotes.parquet from mk.py).
One bet per player x market x game x timing: the rung whose cost is nearest the target price (within 10c; anytime TD has one rung).
Under = buy NO at 1-bid, Over = buy YES at ask; taker fee ceil(7*C*p*(1-p)) per ~$25 order; scalar (DNP) settles at settlement value.
ROI 95% CI by bootstrapping games. Halves: 25a/25b/26a/26b (week<=9 / >9).
  python -I research/wx_rec/mkeval.py
"""
import math, pathlib, sys
import numpy as np, pandas as pd
HERE = pathlib.Path(__file__).parent
Q = pd.read_parquet(HERE / "quotes.parquet")
fsnow = (Q.f_sn.fillna(0) > 0.3) | (Q.f_t.fillna(60) <= 33)
Q["f_rain"] = ((Q.f_pp.fillna(0) >= 60) | (Q.f_pr.fillna(0) >= 2)) & ~fsnow
Q["f70"] = (Q.f_pp.fillna(0) >= 70) & ~fsnow
Q["f_rainwind"] = Q.f_rain & (Q.f_w.fillna(0) >= 10)
Q["f_wind15"] = (Q.f_w.fillna(0) >= 15) & ~Q.f_rain & ~fsnow
Q["f_normal"] = (Q.f_pp.fillna(100) < 30) & (Q.f_w.fillna(99) < 10) & ~fsnow
Q["f_snow"] = fsnow & (Q.f_pp.fillna(0) >= 40)
Q["f_cold"] = (Q.f_t.fillna(60) <= 25) & ~Q.f_rain
Q["half"] = np.where(Q.season == 2025, np.where(Q.week <= 9, "25a", "25b"), np.where(Q.week <= 9, "26a", "26b"))
pos = Q.r_position
Q["role"] = np.select([(pos == "WR") & (Q.r_rk == 1), (pos == "WR") & (Q.r_rk == 2), (pos == "WR") & (Q.r_rk >= 3), (pos == "TE") & (Q.r_rk == 1), pos == "TE", pos == "RB"],
                      ["WR1", "WR2", "WR3", "TE1", "TE2", "RB"], "other")


def fee(c):
    n = max(1, round(25 / max(c, 0.01)))
    return math.ceil(7 * n * c * (1 - c) - 1e-9) / 100 / n


def pick(z, side, tgt):
    z = z.assign(c=np.where(side == "under", 1 - z.bid, z.ask))
    z = z.assign(d=(z.c - tgt).abs())
    z = z.sort_values("d").groupby(["pkey", "when"], as_index=False).head(1)
    if z.st.iloc[0] != "td" if len(z) else False:
        z = z[z.d <= 0.10]
    z = z.copy()
    z["pay"] = np.where(side == "under", 1 - z.y, z.y)
    z["fee"] = z.c.map(fee); z["pnl"] = z.pay - z.c - z.fee; z["stake"] = z.c + z.fee
    return z


def stats(z, B=1000):
    if len(z) == 0:
        return None
    gs = z.groupby("gid")[["pnl", "stake"]].sum(); rng = np.random.default_rng(0)
    i = rng.integers(0, len(gs), (B, len(gs)))
    bs = gs.pnl.values[i].sum(1) / gs.stake.values[i].sum(1)
    h = {k: round(100 * v.pnl.sum() / v.stake.sum(), 0) for k, v in z.groupby("half")}
    hn = z.half.value_counts().to_dict()
    return {"n": len(z), "games": z.gid.nunique(), "win": round(100 * (z.pay > 0.5).mean(), 1), "px": round(z.c.mean(), 2),
            "roi": round(100 * z.pnl.sum() / z.stake.sum(), 1), "ci": [round(100 * np.percentile(bs, 2.5)), round(100 * np.percentile(bs, 97.5))],
            "halves": " ".join(f"{k}:{h[k]:+.0f}({hn[k]})" for k in sorted(h))}


def run(st, roles, side, tgt, wx, when, extra=None):
    z = Q[(Q.st.isin(st if isinstance(st, list) else [st])) & Q.role.isin(roles) & Q[wx] & (Q.when == when)]
    if extra is not None:
        z = z[extra(z)]
    if not len(z):
        return None
    z = pd.concat([pick(g, side, tgt) for _, g in z.groupby("st")])
    return stats(z)


def line(lbl, r):
    if r:
        print(f"{lbl:60s} n={r['n']:4d} g={r['games']:3d} win={r['win']:5.1f} px={r['px']:.2f} ROI={r['roi']:+6.1f} ci={r['ci']}  {r['halves']}")


if __name__ == "__main__":
    for wx in ["f_rain", "f70", "rain", "f_normal"]:
        print("=====", wx)
        for when in ["d1_2", "h3_24", "kick"]:
            for st in ["rec_yds", "rec", ["rec_yds", "rec"]]:
                for roles in (["WR1"], ["WR2"], ["WR3"], ["WR2", "WR3"], ["TE1"], ["RB"]):
                    for side in ["under", "over"]:
                        for tgt in [0.5, 0.6]:
                            line(f"{wx} {when} {st} {'+'.join(roles)} {side}@{tgt}", run(st, roles, side, tgt, wx, when))
