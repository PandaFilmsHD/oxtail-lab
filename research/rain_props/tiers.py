"""Extra cuts on bets.csv.gz: forecast-intensity tiers, pass-TD rungs, QB tiers.  python research/rain_props/tiers.py"""
import pathlib, numpy as np, pandas as pd
HERE = pathlib.Path(__file__).parent
B = pd.read_csv(HERE / "bets.csv.gz")
B["mk"] = B.st + np.where(B.st.isin(["rec_yds", "rec", "td", "rush_yds"]), "_" + B.pos.astype(str), "")
B["pnl"] = B.pay - B.c - B.fee; B["stake"] = B.c + B.fee
fsnow = (B.f_sn.fillna(0) > 0.3) | (B.f_t.fillna(60) <= 33)
B["f_heavy"] = ((B.f_pr.fillna(0) >= 3) | ((B.f_pp.fillna(0) >= 80) & (B.f_pr.fillna(0) >= 1))) & ~fsnow
B["f_rain70"] = (B.f_pp.fillna(0) >= 70) & ~fsnow
B["f_rain40"] = (B.f_pp.fillna(0) >= 40) & ~fsnow


def r(z, lab):
    if len(z) == 0:
        print(f"{lab:55s} n=0"); return
    print(f"{lab:55s} n={len(z):4d} games={z.gid.nunique():3d} win={100*(z.pay>0.5).mean():5.1f} px={z.c.mean():.2f} ROI={100*z.pnl.sum()/z.stake.sum():+6.1f}"
          f"  by season {[(s, len(zz), round(100*zz.pnl.sum()/zz.stake.sum(),1)) for s, zz in z.groupby('season')]}")


U = B[(B.side == "under") & (B.when == "h3_24")]
SETS = {"PASSGAME": ["pass_yds", "rec_yds_WR", "rec_yds_TE", "rec_WR", "rec_TE"], "pass_yds": ["pass_yds"], "pass_tds": ["pass_tds"],
        "RB rec+recyds": ["rec_yds_RB", "rec_RB"], "TE rec+recyds": ["rec_yds_TE", "rec_TE"], "WR rec+recyds": ["rec_yds_WR", "rec_WR"], "rush_yds_RB": ["rush_yds_RB"]}
for g in ["f_rain40", "f_rain", "f_rain70", "f_heavy", "normal"]:
    for tgt in (0.5, 0.6):
        for nm, mks in SETS.items():
            r(U[(U.tgt == tgt) & U.mk.isin(mks) & U[g]], f"{g} {tgt} under {nm}")
    print()
print("pass TD unders by strike (h3_24, any rung chosen near 50/60), forecast rain>=60%:")
P = B[(B.st == "pass_tds") & (B.side == "under") & (B.when == "h3_24")]
for g in ["f_rain", "f_rain40", "normal"]:
    for k in [0.5, 1.5, 2.5]:
        z = P[P[g] & (P.strike == k)].drop_duplicates(["gid", "player", "strike"]); r(z, f"{g} pass TD under {k}")
# QB quality: use season pass TD avg proxy = strike of 60c rung? use prior-season-to-date stats
S = pd.concat([pd.read_csv(f"/home/claude/rpdata/sp/w_{y}.csv", usecols=["player_display_name", "season", "week", "position", "passing_epa", "attempts"], low_memory=False) for y in (2025, 2026)])
S = S[S.position == "QB"].sort_values(["player_display_name", "season", "week"])
S["epa_pp"] = S.groupby(["player_display_name", "season"]).passing_epa.transform(lambda s: s.shift().expanding().sum()) / S.groupby(["player_display_name", "season"]).attempts.transform(lambda s: s.shift().expanding().sum())
S["wk"] = S.week
q = S[["player_display_name", "season", "wk", "epa_pp"]]
Q = B[B.st.isin(["pass_tds", "pass_yds"]) & (B.side == "under") & (B.when == "h3_24")].merge(q, left_on=["player", "season", "week"], right_on=["player_display_name", "season", "wk"], how="left")
Q["tier"] = np.where(Q.epa_pp.isna(), "new/backup", np.where(Q.epa_pp < 0.0, "weak", "good"))
for g in ["f_rain40", "f_rain", "normal"]:
    for st in ["pass_tds", "pass_yds"]:
        for t in ["weak", "good", "new/backup"]:
            r(Q[(Q.st == st) & (Q.tgt == 0.6) & Q[g] & (Q.tier == t)], f"{g} {st} under 60c QB {t}")
