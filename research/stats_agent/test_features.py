"""Test candidate stats on top of a baseline recipe, out of sample.

Usage: python3 -I test_features.py <dataset parquet from build_dataset.py> <group: routes|all> <out json>

Baseline (per position, per target) = OLS on the model's own recipe inputs, fit on training seasons only:
  PPR pts : season avg, last-4 avg, xFP (non-TD xFP x shrunk efficiency + xTD, half season / half last 4, as analyze.py),
            xFP x (Vegas implied total ratio - 1), xFP x matchup factor
  props   : season avg of the stat, last-4 avg, expected stat (ffopportunity) season + last 4, expected x (implied ratio - 1)
Candidate = baseline + feature (centered, missing -> train mean) + feature x scale (multiplicative effect).
Scored on MAE: main split train 2019-2023 / test 2024 and 2025 separately; plus leave-one-season-out over all seasons.
Features from FTN charting only exist 2022+: those use train 2022-2023 / test 2024, 2025, and LOSO over 2022-2025.
"""
import sys, json
import numpy as np, pandas as pd

D = pd.read_parquet(sys.argv[1]); GROUP = sys.argv[2]; OUT = sys.argv[3]
D = D[(D.n_prior >= 3) & (D.week >= 4) & D.x_ntd_avg.notna() & D.it.notna()].copy()
k = D.position.map({"QB": 12, "RB": 16}).fillna(8)
n = D.n_prior
eff = (1 + (D.ntd_act_avg / D.x_ntd_avg.clip(lower=0.1) - 1) * n / (n + k)).clip(0.75, 1.35)
D["xf"] = (0.5 * D.x_ntd_avg + 0.5 * D.x_ntd_l4) * eff + 0.5 * D.x_td_avg + 0.5 * D.x_td_l4
for s in ("recyd", "rec", "rushyd"):
    D[f"xm_{s}"] = 0.5 * D[f"x_{s}_avg"] + 0.5 * D[f"x_{s}_l4"]
D["it1"] = D.itr - 1
D = D.replace([np.inf, -np.inf], np.nan)
for c in ("pts", "recyd", "rec", "rushyd"):
    D[c] = D[c].fillna(0)

TARGETS = {
    "pts": (["pts_avg", "pts_l4", "xf"], "xf", [("xf", "it1"), ("xf", "mf")]),
    "recyd": (["recyd_avg", "recyd_l4", "x_recyd_avg", "x_recyd_l4"], "xm_recyd", [("xm_recyd", "it1")]),
    "rec": (["rec_avg", "rec_l4", "x_rec_avg", "x_rec_l4"], "xm_rec", [("xm_rec", "it1")]),
    "rushyd": (["rushyd_avg", "rushyd_l4", "x_rushyd_avg", "x_rushyd_l4"], "xm_rushyd", [("xm_rushyd", "it1")]),
}
POS_T = {"pts": ["WR", "TE", "RB", "QB"], "recyd": ["WR", "TE", "RB"], "rec": ["WR", "TE", "RB"], "rushyd": ["RB", "QB"]}

D["sutphen"] = ((D.snap_avg >= .60) & (D.route_pct_avg >= .75) & (D.tsh_avg >= .18)).astype(float)
D["sutphen_l3"] = ((D.snap_l3 >= .60) & (D.route_pct_l3 >= .75) & (D.tsh_l3 >= .18)).astype(float)
D["sutphen_proxy"] = ((D.snap_avg >= .60) & (D.tsh_avg >= .18)).astype(float)   # in-season version: snap% + target share only
D["hurt_last"] = (D.snap_l1 < 0.6 * D.snap_avg).astype(float)   # stand-in for analyze.py HURT_LAST (left last game early)
D["route_x_tprr"] = D.route_pct_avg * D.tprr_avg
D["proxy_x_tprr"] = D.snap_avg * D.proxy_tprr_avg
D["tsh_x_tprr"] = D.tsh_avg * D.tprr_avg

ROUTES = {
    "route% season": ["route_pct_avg"], "route% last3": ["route_pct_l3"], "route% last1": ["route_pct_l1"],
    "route% trend (l3 - season)": ["route_trend"],
    "TPRR season": ["tprr_avg"], "TPRR last3": ["tprr_l3"], "YPRR season": ["yprr_avg"],
    "route% x TPRR (season)": ["route_x_tprr"],
    "route% + TPRR + YPRR": ["route_pct_avg", "tprr_avg", "yprr_avg"],
    "target share season": ["tsh_avg"], "target share last1": ["tsh_l1"], "target share last3": ["tsh_l3"], "target share last4": ["tsh_l4"],
    "target share season+last3": ["tsh_avg", "tsh_l3"],
    "air yards share season": ["ash_avg"], "air yards share last3": ["ash_l3"], "WOPR season": ["wopr_avg"], "WOPR last3": ["wopr_l3"],
    "snap% season": ["snap_avg"], "snap% last3": ["snap_l3"],
    "Sutphen tier flag (season)": ["sutphen"], "Sutphen tier flag (last3)": ["sutphen_l3"], "Sutphen flag, in-season proxy (snap+tsh)": ["sutphen_proxy"],
    "PROXY route% (snap% x team dropback rate)": ["proxy_rp_avg"], "PROXY TPRR season (tgt / snaps x db rate)": ["proxy_tprr_avg"],
    "PROXY TPRR last3": ["proxy_tprr_l3"], "PROXY YPRR season": ["proxy_yprr_avg"], "PROXY route% x TPRR": ["proxy_x_tprr"],
    "targets per snap season": ["tgt_per_snap_avg"],
    "snap% last1": ["snap_l1"], "snap% last1 + last3": ["snap_l1", "snap_l3"], "route% last1 + last3": ["route_pct_l1", "route_pct_l3"],
    "snap% last1 + route% last1": ["snap_l1", "route_pct_l1"],
    "hurt-last-game flag only (already in model)": ["hurt_last"],
    "hurt flag + snap% l1+l3 + tsh season+l3": ["hurt_last", "snap_l1", "snap_l3", "tsh_avg", "tsh_l3"],
    "hurt flag + route% l1+l3 + tsh season+l3": ["hurt_last", "route_pct_l1", "route_pct_l3", "tsh_avg", "tsh_l3"],
    "BUNDLE in-season: snap% l1+l3 + tsh season+l3": ["snap_l1", "snap_l3", "tsh_avg", "tsh_l3"],
    "BUNDLE in-season: snap% l1+l3 + WOPR season+l3": ["snap_l1", "snap_l3", "wopr_avg", "wopr_l3"],
    "BUNDLE post-season: route% l1+l3 + tsh season+l3": ["route_pct_l1", "route_pct_l3", "tsh_avg", "tsh_l3"],
    "BUNDLE post-season: route% l1+l3 + TPRR season + tsh season+l3": ["route_pct_l1", "route_pct_l3", "tprr_avg", "tsh_avg", "tsh_l3"],
}
OTHER = {
    "aDOT": ["adot_avg"], "RACR": ["racr_avg"], "deep target rate (20+ air)": ["deep_rate"],
    "end-zone target share": ["ez_sh"], "inside-10 target share": ["i10_tsh"], "red-zone target share": ["rz_tsh"],
    "goal-line (in 5) carry share of team i10 plays": ["gl_csh"], "inside-10 carry share": ["i10_csh"], "red-zone carry share": ["rz_csh"],
    "carry share season": ["csh_avg"], "carry share last3": ["csh_l3"],
    "first-read target share (FTN)": ["fr_sh"], "catchable target rate (FTN)": ["catchable_rate"], "contested target rate (FTN)": ["contested_rate"],
    "yards before contact / att (PFR)": ["ybc_att"], "yards after contact / att (PFR)": ["yac_att"], "broken tackles / touch (PFR)": ["btk_touch"],
    "drop rate (PFR)": ["drop_rate"], "YAC / reception": ["yac_rec"], "1st downs / target": ["fd_tgt"], "rush 1st downs / carry": ["rush_fd_car"],
    "NGS separation": ["avg_separation_avg"], "NGS cushion": ["avg_cushion_avg"], "NGS YAC over expected": ["avg_yac_above_expectation_avg"],
    "NGS rush yds over expected / att": ["rush_yards_over_expected_per_att_avg"], "NGS 8+ box rate": ["percent_attempts_gte_eight_defenders_avg"],
    "NGS QB time to throw": ["avg_time_to_throw_avg"], "NGS QB CPOE": ["completion_percentage_above_expectation_avg"],
    "QB pressured % (PFR)": ["times_pressured_pct_avg"], "QB bad throw % (PFR)": ["passing_bad_throw_pct_avg"],
    "team plays / game": ["t_plays_avg"], "team PROE": ["t_proe_avg"], "team neutral pass rate": ["t_neu_pass_avg"], "team neutral pace (sec/play)": ["t_sec_play_avg"],
    "team no-huddle rate": ["t_nh_avg"], "team red-zone plays / game": ["rzp_avg"],
    "OL: team QB-hit rate allowed": ["t_press_avg"], "OL: team sack rate allowed": ["t_sack_avg"],
    "opp pressure (QB-hit) rate": ["d_press_avg"], "opp sack rate": ["d_sack_avg"], "opp explosive play rate allowed": ["d_expl_avg"],
    "opp EPA/play allowed": ["d_epa_avg"], "opp yards per pass play allowed": ["d_ypa_avg"],
    "spread (game script)": ["spread"], "game total": ["total"], "home": ["home"], "divisional game": ["div"],
    "rest days": ["rest"], "rest edge vs opp": ["rest_diff"], "short week (<=5 days)": ["short"], "off bye (rest >= 13)": ["off_bye"],
    "dome": ["dome"], "wind (outdoor)": ["wind"], "cold (<40F)": ["cold"], "west-coast team, 1pm ET game": ["west_early"],
    "teammates out: vacated target share": ["vac_tsh"], "teammates out: vacated carry share": ["vac_csh"],
    "own practice DNP/limited (played)": ["dnp_lim"], "questionable tag (played)": ["questionable"],
    "last season ppg (prior)": ["ly_ppg"], "last season ppg, fades by week": ["ly_fade"],
    "snap% trend (l3 - season)": ["snap_trend"], "target share trend (l3 - season)": ["tsh_trend"],
    "QB passing CPOE (nflverse) season": ["cpoe_avg"],
}
WEST = {"LAR", "LAC", "SF", "SEA", "LV", "ARI"}
D["rest_diff"] = D.rest - D.opp_rest
D["short"] = (D.rest <= 5).astype(float); D["off_bye"] = (D.rest >= 13).astype(float)
D["cold"] = (D.temp.fillna(60) < 40).astype(float) * (1 - D.dome)
D["wind"] = D.wind.fillna(0)
D["west_early"] = (D.team.isin(WEST) & D.gametime.fillna("").str.startswith(("09", "13")) & (D.home == 0)).astype(float)
D["ly_fade"] = D.ly_ppg * np.clip((10 - D.week) / 6, 0, 1)
# QB rows: their own QB stats are the QB features; for receivers use their QB's season-to-date values
qb = D[D.position == "QB"].sort_values("att", ascending=False).drop_duplicates(["season", "week", "team"])
for c in ("avg_time_to_throw_avg", "completion_percentage_above_expectation_avg", "times_pressured_pct_avg", "passing_bad_throw_pct_avg", "cpoe_avg"):
    m = qb.set_index(["season", "week", "team"])[c]
    v = pd.Series(list(zip(D.season, D.week, D.team))).map(m).values
    D[c] = np.where(D.position == "QB", D[c], v)

D = D.replace([np.inf, -np.inf], np.nan)
BASE_EXTRA = []
if GROUP == "incr":   # everything tested on top of the recommended in-season usage bundle
    BASE_EXTRA = ["snap_l1", "snap_l3", "tsh_avg", "tsh_l3"]
    CANDS = {k: v for k, v in {**ROUTES, **OTHER}.items() if k in (
        "first-read target share (FTN)", "carry share season", "carry share last3", "teammates out: vacated carry share",
        "teammates out: vacated target share", "team red-zone plays / game", "last season ppg (prior)", "red-zone target share",
        "team plays / game", "rush 1st downs / carry", "route% last1", "route% last1 + last3", "WOPR season", "TPRR season", "YPRR season",
        "Sutphen tier flag (season)", "Sutphen flag, in-season proxy (snap+tsh)", "air yards share season", "spread (game script)",
        "end-zone target share", "inside-10 target share", "aDOT", "team PROE", "OL: team sack rate allowed")}
    CANDS["carry share season+last3"] = ["csh_avg", "csh_l3"]
    CANDS["carry share l3 + vacated carry share"] = ["csh_l3", "vac_csh"]
    CANDS["RB pack: carry share l3 + vacated carry + team RZ plays"] = ["csh_l3", "vac_csh", "rzp_avg"]
else:
    CANDS = ROUTES if GROUP == "routes" else {**ROUTES, **OTHER}
FTN = {"first-read target share (FTN)", "catchable target rate (FTN)", "contested target rate (FTN)"}


def ols(X, y):
    return np.linalg.lstsq(X, y, rcond=None)[0]


def design(df, t, feats, stats):
    base, scale, inter = TARGETS[t]
    cols = [df[c].fillna(0).values for c in base] + [df[a].values * df[b].values for a, b in inter] + [np.ones(len(df))]
    sc = df[scale].fillna(0).values
    for f in BASE_EXTRA + [f for f in feats if f not in BASE_EXTRA]:
        mu, sd = stats[f]
        z = ((df[f] - mu) / sd).fillna(0).clip(-4, 4).values
        cols += [z, z * sc]
    return np.nan_to_num(np.column_stack(cols))


def run(sub, t, feats, train_years, test_years):
    tr = sub[sub.season.isin(train_years)]
    stats = {f: (tr[f].mean(), tr[f].std() or 1.0) for f in feats + BASE_EXTRA}
    res = {}
    Xb, Xc = design(tr, t, [], stats), design(tr, t, feats, stats)
    bb, bc = ols(Xb, tr[t].values), ols(Xc, tr[t].values)
    for y in test_years:
        te = sub[sub.season == y]
        if te.empty:
            continue
        eb = np.abs(design(te, t, [], stats) @ bb - te[t].values).mean()
        ec = np.abs(design(te, t, feats, stats) @ bc - te[t].values).mean()
        res[y] = (eb, ec, len(te))
    return res


out = {}
for name, feats in CANDS.items():
    first = 2022 if name in FTN else 2019
    yrs = list(range(first, 2026))
    for t, poss in POS_T.items():
        for pos in poss:
            sub = D[(D.position == pos) & D.season.isin(yrs)]
            if sub[feats].notna().mean().min() < 0.3:
                continue
            main = run(sub, t, feats, [y for y in yrs if y <= 2023], [2024, 2025])
            loso = {}
            for y in yrs:
                loso.update(run(sub, t, feats, [x for x in yrs if x != y], [y]))
            g = {y: 100 * (b - c) / b for y, (b, c, _) in main.items()}
            gl = [100 * (b - c) / b for (b, c, _) in loso.values()]
            out[f"{name}|{t}|{pos}"] = dict(feature=name, target=t, pos=pos, mae_base_24=round(main[2024][0], 3), mae_base_25=round(main[2025][0], 3),
                                            gain_pct_24=round(g[2024], 2), gain_pct_25=round(g[2025], 2),
                                            gain_pts_24=round(main[2024][0] - main[2024][1], 3), gain_pts_25=round(main[2025][0] - main[2025][1], 3),
                                            loso_mean_pct=round(float(np.mean(gl)), 2), loso_wins=int(sum(x > 0 for x in gl)), loso_n=len(gl),
                                            n_test=main[2024][2] + main[2025][2])
    print(name, "done", flush=True)
json.dump(out, open(OUT, "w"), indent=1)
