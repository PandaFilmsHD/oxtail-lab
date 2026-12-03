"""Summarize bets.csv.gz (from market_test.py): ROI after taker fee by weather group x market x side x rung x timing.
  python research/rain_props/summarize.py [when] [tgt]     -> prints tables, writes market_summary.json
"""
import json, sys, pathlib
import numpy as np, pandas as pd
HERE = pathlib.Path(__file__).parent
B = pd.read_csv(HERE / "bets.csv.gz")
B["mk"] = B.st + np.where(B.st.isin(["rec_yds", "rec", "td", "rush_yds"]), "_" + B.pos.astype(str), "")
B["pnl"] = B.pay - B.c - B.fee; B["stake"] = B.c + B.fee
rng = np.random.default_rng(1)


def summ(z):
    if len(z) == 0:
        return None
    g = z.groupby("gid")[["pnl", "stake"]].sum()
    bs = [g.pnl.values[i].sum() / g.stake.values[i].sum() for i in (rng.integers(0, len(g), len(g)) for _ in range(300))] if len(g) > 2 else [0]
    return {"n": len(z), "games": z.gid.nunique(), "win": round(100 * (z.pay > 0.5).mean(), 1), "px": round(z.c.mean(), 3),
            "roi": round(100 * z.pnl.sum() / z.stake.sum(), 1), "ci": [round(100 * np.percentile(bs, 2.5), 1), round(100 * np.percentile(bs, 97.5), 1)],
            "halves": {h: round(100 * zz.pnl.sum() / zz.stake.sum(), 1) for h, zz in z.groupby("half")} , "nh": z.groupby("half").size().to_dict()}


MK = ["pass_yds", "pass_tds", "rec_yds_WR", "rec_yds_TE", "rec_yds_RB", "rec_WR", "rec_TE", "rec_RB", "rush_yds_RB", "rush_yds_QB", "td_WR", "td_TE", "td_RB"]
GR = ["normal", "light_rain", "rain", "heavy_rain", "rain_wind10", "wind15any", "snow", "f_normal", "f_rain", "f_rainwind", "f_wind15", "f_bad"]
out = {}
for when in ["kick", "h3_24", "d1_2"]:
    for tgt in [0.5, 0.6]:
        for side in ["under", "over"]:
            z0 = B[(B.when == when) & (B.tgt == tgt) & (B.side == side)]
            for mk in MK + ["PASSGAME", "RECALL"]:
                if mk == "PASSGAME":
                    z1 = z0[z0.mk.isin(["pass_yds", "rec_yds_WR", "rec_yds_TE", "rec_WR", "rec_TE"])]
                elif mk == "RECALL":
                    z1 = z0[z0.st.isin(["rec_yds", "rec"])]
                else:
                    z1 = z0[z0.mk == mk]
                for g in GR:
                    r = summ(z1[z1[g]])
                    if r:
                        out[f"{when}|{tgt}|{side}|{mk}|{g}"] = r
json.dump(out, open(HERE / "market_summary.json", "w"))
when = sys.argv[1] if len(sys.argv) > 1 else "h3_24"; tgt = float(sys.argv[2]) if len(sys.argv) > 2 else 0.5
for side in ["under", "over"]:
    print(f"\n== {when} rung~{tgt} {side}: ROI% (n bets)")
    G = ["normal", "light_rain", "rain", "heavy_rain", "rain_wind10", "wind15any", "snow", "f_normal", "f_rain", "f_rainwind", "f_wind15", "f_bad"]
    print("market".ljust(12) + "".join(g[:10].rjust(14) for g in G))
    for mk in MK + ["PASSGAME", "RECALL"]:
        s = mk.ljust(12)
        for g in G:
            r = out.get(f"{when}|{tgt}|{side}|{mk}|{g}")
            s += (f"{r['roi']:+.0f}({r['n']})" if r else "-").rjust(14)
        print(s)
