"""Backtest the final candidate rules across timings.  python research/rain_props/rules.py"""
import pathlib, numpy as np, pandas as pd
HERE = pathlib.Path(__file__).parent
B = pd.read_csv(HERE / "bets.csv.gz")
B["mk"] = B.st + np.where(B.st.isin(["rec_yds", "rec", "td", "rush_yds"]), "_" + B.pos.astype(str), "")
B["pnl"] = B.pay - B.c - B.fee; B["stake"] = B.c + B.fee
fsnow = (B.f_sn.fillna(0) > 0.3) | (B.f_t.fillna(60) <= 33)
B["f60"] = ((B.f_pp.fillna(0) >= 60) | (B.f_pr.fillna(0) >= 2)) & ~fsnow
B["f70"] = (B.f_pp.fillna(0) >= 70) & ~fsnow
RULES = {"A pass TDs under @60c": (["pass_tds"], 0.6), "B pass yds under @50c": (["pass_yds"], 0.5), "B' pass yds under @60c": (["pass_yds"], 0.6),
         "C RB rec yds+catches under @50c": (["rec_yds_RB", "rec_RB"], 0.5), "D TE rec yds+catches under @60c": (["rec_yds_TE", "rec_TE"], 0.6),
         "E WR rec yds+catches under @60c": (["rec_yds_WR", "rec_WR"], 0.6), "F RB rush yds under @50c": (["rush_yds_RB"], 0.5),
         "ALL A-D": (None, None)}
for g in ["f60", "f70", "normal"]:
    for when in ["d1_2", "h3_24", "kick"]:
        for nm, (mks, tgt) in RULES.items():
            if mks is None:
                parts = [B[(B.side == "under") & (B.when == when) & (B.tgt == t) & B.mk.isin(m) & B[g]] for m, t in [RULES[k] for k in list(RULES)[:5] if not k.startswith("B'")]]
                z = pd.concat(parts)
            else:
                z = B[(B.side == "under") & (B.when == when) & (B.tgt == tgt) & B.mk.isin(mks) & B[g]]
            if len(z):
                gs = z.groupby("gid")[["pnl", "stake"]].sum(); rng = np.random.default_rng(0)
                bs = [gs.pnl.values[i].sum() / gs.stake.values[i].sum() for i in (rng.integers(0, len(gs), len(gs)) for _ in range(500))]
                print(f"{g:6s} {when:5s} {nm:34s} n={len(z):4d} games={z.gid.nunique():3d} win={100*(z.pay>0.5).mean():5.1f} px={z.c.mean():.2f} ROI={100*z.pnl.sum()/z.stake.sum():+6.1f} "
                      f"ci=[{100*np.percentile(bs,2.5):+.0f},{100*np.percentile(bs,97.5):+.0f}] 2025={100*z[z.season==2025].pnl.sum()/max(z[z.season==2025].stake.sum(),1e-9):+.0f}(n{(z.season==2025).sum()}) 2026={100*z[z.season==2026].pnl.sum()/max(z[z.season==2026].stake.sum(),1e-9):+.0f}(n{(z.season==2026).sum()})")
    print()
