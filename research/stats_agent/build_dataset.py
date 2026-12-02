"""Build one player-game table (2019-2025 REG, QB/RB/WR/TE) with targets, a baseline recipe and every candidate stat,
all candidate features computed ONLY from games before the one being predicted (same season, like the live model).

Usage: python3 -I build_dataset.py <raw nflverse folder> <out parquet>
Raw folder holds the nflverse/ffverse files downloaded by fetch_raw.sh (stats_YYYY, pbp_YYYY, part_YYYY, snaps_YYYY, ep_YYYY,
pfr_*_YYYY, ftn_YYYY, ngs_*.parquet, inj_YYYY, players.parquet, games.csv).
"""
import sys, pathlib
import numpy as np, pandas as pd

RAW = pathlib.Path(sys.argv[1]); OUT = sys.argv[2]
SEASONS = list(range(2019, 2026))
FIX = {"LA": "LAR", "WAS": "WSH", "JAC": "JAX", "LVR": "LV", "OAK": "LV", "SD": "LAC", "STL": "LAR"}
fx = lambda s: s.replace(FIX)
S = dict(py=0.04, ptd=6, int=-2, ry=0.1, rtd=6, rec=1, recy=0.1, retd=6, fl=-2, two=2)   # same as history_backtest.py


def pts(r):
    g = lambda c: r[c].fillna(0)
    return (g("passing_yards") * S["py"] + g("passing_tds") * S["ptd"] + g("passing_interceptions") * S["int"] + g("rushing_yards") * S["ry"] +
            g("rushing_tds") * S["rtd"] + g("receptions") * S["rec"] + g("receiving_yards") * S["recy"] + g("receiving_tds") * S["retd"] +
            (g("rushing_fumbles_lost") + g("receiving_fumbles_lost") + g("sack_fumbles_lost")) * S["fl"] +
            (g("passing_2pt_conversions") + g("rushing_2pt_conversions") + g("receiving_2pt_conversions")) * S["two"])


players = pd.read_parquet(RAW / "players.parquet", columns=["gsis_id", "pfr_id"]).dropna()
PFR2GSIS = dict(zip(players.pfr_id, players.gsis_id))
games = pd.read_csv(RAW / "games.csv", low_memory=False)
games = games[(games.game_type == "REG") & games.season.isin(SEASONS)].copy()

frames = []
for y in SEASONS:
    st = pd.read_parquet(RAW / f"stats_{y}.parquet")
    st = st[(st.season_type == "REG") & st.position.isin(["QB", "RB", "WR", "TE"])].copy()
    d = st[["player_id", "player_display_name", "position", "season", "week", "game_id", "team", "opponent_team"]].copy()
    d["pts"] = pts(st)
    d["atd"] = (st.passing_tds.fillna(0) * 6 + st.rushing_tds.fillna(0) * 6 + st.receiving_tds.fillna(0) * 6)
    for a, b in (("tgt", "targets"), ("rec", "receptions"), ("recyd", "receiving_yards"), ("car", "carries"), ("rushyd", "rushing_yards"),
                 ("airyd", "receiving_air_yards"), ("tsh", "target_share"), ("ash", "air_yards_share"), ("wopr", "wopr"), ("racr", "racr"),
                 ("att", "attempts"), ("passyd", "passing_yards"), ("yac", "receiving_yards_after_catch"), ("rec_fd", "receiving_first_downs"),
                 ("rec20", "receiving_20"), ("rush_fd", "rushing_first_downs"), ("cpoe", "passing_cpoe"), ("pass_epa", "passing_epa"),
                 ("sacks", "sacks_suffered")):
        d[a] = st[b].astype(float)
    d[["tsh", "ash", "wopr"]] = d[["tsh", "ash", "wopr"]].fillna(0)

    # expected stats (ffopportunity)
    ep = pd.read_csv(RAW / f"ep_{y}.csv", low_memory=False)
    ep = ep[ep.week <= 18]
    ep["x_td"] = ep.pass_touchdown_exp.fillna(0) * 6 + ep.rush_touchdown_exp.fillna(0) * 6 + ep.rec_touchdown_exp.fillna(0) * 6
    ep["x_ntd"] = (ep.pass_yards_gained_exp.fillna(0) * .04 - ep.pass_interception_exp.fillna(0) * 2 + ep.rush_yards_gained_exp.fillna(0) * .1 +
                   ep.receptions_exp.fillna(0) + ep.rec_yards_gained_exp.fillna(0) * .1 +
                   (ep.pass_two_point_conv_exp.fillna(0) + ep.rush_two_point_conv_exp.fillna(0) + ep.rec_two_point_conv_exp.fillna(0)) * 2)
    ep = ep.rename(columns={"rec_yards_gained_exp": "x_recyd", "receptions_exp": "x_rec", "rush_yards_gained_exp": "x_rushyd"})
    d = d.merge(ep[["player_id", "week", "x_td", "x_ntd", "x_recyd", "x_rec", "x_rushyd"]].drop_duplicates(["player_id", "week"]), on=["player_id", "week"], how="left")

    # snaps
    sn = pd.read_parquet(RAW / f"snaps_{y}.parquet")
    sn = sn[sn.game_type == "REG"]
    sn["player_id"] = sn.pfr_player_id.map(PFR2GSIS)
    sn = sn.dropna(subset=["player_id"]).drop_duplicates(["player_id", "week"])
    d = d.merge(sn[["player_id", "week", "offense_snaps", "offense_pct"]], on=["player_id", "week"], how="left")
    d = d.rename(columns={"offense_snaps": "snaps", "offense_pct": "snap"})

    # play by play: team dropbacks / plays, red zone, end zone, team pace, PROE, pressure
    pb = pd.read_parquet(RAW / f"pbp_{y}.parquet", columns=["game_id", "play_id", "season_type", "week", "posteam", "defteam", "qb_dropback", "pass", "rush",
                                                           "play_type", "yardline_100", "air_yards", "receiver_player_id", "rusher_player_id", "xpass", "pass_oe",
                                                           "wp", "half_seconds_remaining", "game_seconds_remaining", "qb_hit", "sack", "yards_gained", "score_differential",
                                                           "down", "epa", "no_huddle", "shotgun"])
    pb = pb[pb.season_type == "REG"]
    sc = pb[(pb["pass"] == 1) | (pb["rush"] == 1)].copy()
    sc["neutral"] = sc.wp.between(0.2, 0.8) & (sc.half_seconds_remaining > 120)
    tm = sc.groupby(["game_id", "posteam"]).agg(t_plays=("play_id", "size"), t_db=("qb_dropback", "sum"), t_pass=("pass", "sum"),
                                                t_proe=("pass_oe", "mean"), t_nh=("no_huddle", "mean")).reset_index()
    neu = sc[sc.neutral].groupby(["game_id", "posteam"]).agg(t_neu_pass=("pass", "mean"), t_neu_n=("play_id", "size")).reset_index()
    tm = tm.merge(neu, on=["game_id", "posteam"], how="left")
    # neutral pace: seconds per play in neutral situations (game clock gap to next play of same team within the drive approximated)
    sc = sc.sort_values(["game_id", "play_id"])
    sc["gap"] = sc.groupby(["game_id", "posteam"]).game_seconds_remaining.diff(-1)
    pace = sc[sc.neutral & sc.gap.between(1, 60)].groupby(["game_id", "posteam"]).gap.mean().rename("t_sec_play").reset_index()
    tm = tm.merge(pace, on=["game_id", "posteam"], how="left")
    db = sc[sc.qb_dropback == 1]
    pr = db.groupby(["game_id", "posteam"]).agg(t_press=("qb_hit", "mean"), t_sack=("sack", "mean")).reset_index()
    tm = tm.merge(pr, on=["game_id", "posteam"], how="left")
    # what the defense allows: explosive pass/rush plays, EPA per play, pressure generated
    dfa = sc.assign(expl=((sc["pass"] == 1) & (sc.yards_gained >= 20)) | ((sc["rush"] == 1) & (sc.yards_gained >= 10)))
    dd = dfa.groupby(["game_id", "defteam"]).agg(d_expl=("expl", "mean"), d_epa=("epa", "mean")).reset_index()
    dd2 = db.groupby(["game_id", "defteam"]).agg(d_press=("qb_hit", "mean"), d_sack=("sack", "mean")).reset_index()
    dd = dd.merge(dd2, on=["game_id", "defteam"], how="left")
    pas = sc[sc["pass"] == 1].groupby(["game_id", "defteam"]).yards_gained.mean().rename("d_ypa").reset_index()
    dd = dd.merge(pas, on=["game_id", "defteam"], how="left")
    # player red zone / end zone / inside 10
    t = sc[sc.receiver_player_id.notna()]
    rz = t.assign(rz_tgt=t.yardline_100 <= 20, i10_tgt=t.yardline_100 <= 10, ez_tgt=t.air_yards >= t.yardline_100, deep_tgt=t.air_yards >= 20) \
        .groupby(["game_id", "receiver_player_id"])[["rz_tgt", "i10_tgt", "ez_tgt", "deep_tgt"]].sum().reset_index().rename(columns={"receiver_player_id": "player_id"})
    r = sc[sc.rusher_player_id.notna() & (sc["rush"] == 1)]
    rzc = r.assign(rz_car=r.yardline_100 <= 20, gl_car=r.yardline_100 <= 5, i10_car=r.yardline_100 <= 10) \
        .groupby(["game_id", "rusher_player_id"])[["rz_car", "gl_car", "i10_car"]].sum().reset_index().rename(columns={"rusher_player_id": "player_id"})
    trz = sc.assign(rzp=sc.yardline_100 <= 20, i10p=sc.yardline_100 <= 10).groupby(["game_id", "posteam"])[["rzp", "i10p"]].sum().reset_index()
    tgtteam = t.groupby(["game_id", "posteam"]).size().rename("t_tgts").reset_index()
    tm = tm.merge(trz, on=["game_id", "posteam"], how="left").merge(tgtteam, on=["game_id", "posteam"], how="left")
    tm["posteam"] = fx(tm.posteam); dd["defteam"] = fx(dd.defteam)
    d["team"] = fx(d.team); d["opponent_team"] = fx(d.opponent_team)
    d = d.merge(tm.rename(columns={"posteam": "team"}), on=["game_id", "team"], how="left")
    d = d.merge(rz, on=["game_id", "player_id"], how="left").merge(rzc, on=["game_id", "player_id"], how="left")
    d = d.merge(dd.rename(columns={"defteam": "opponent_team"}), on=["game_id", "opponent_team"], how="left")
    for c in ("rz_tgt", "i10_tgt", "ez_tgt", "deep_tgt", "rz_car", "gl_car", "i10_car"):
        d[c] = d[c].fillna(0)
    t_car = d.groupby(["game_id", "team"]).car.transform("sum")
    d["csh"] = d.car / t_car.replace(0, np.nan)

    # participation: on the field for dropbacks = routes (true route participation for WR; RB/TE also block, so it's an upper bound)
    pp = pd.read_parquet(RAW / f"part_{y}.parquet", columns=["nflverse_game_id", "play_id", "offense_players"])
    pp = pp.merge(pb[pb.qb_dropback == 1][["game_id", "play_id", "posteam"]], left_on=["nflverse_game_id", "play_id"], right_on=["game_id", "play_id"])
    pp = pp[pp.offense_players.fillna("") != ""]
    team_db = pp.groupby(["game_id", "posteam"]).size().rename("t_db_part").reset_index()
    ex = pp[["game_id", "posteam", "offense_players"]].assign(player_id=pp.offense_players.str.split(";")).explode("player_id")
    routes = ex.groupby(["game_id", "player_id"]).size().rename("routes").reset_index()
    d = d.merge(routes, on=["game_id", "player_id"], how="left")
    team_db["posteam"] = fx(team_db.posteam)
    d = d.merge(team_db.rename(columns={"posteam": "team"}), on=["game_id", "team"], how="left")
    d["routes"] = d.routes.fillna(0)
    d["route_pct"] = d.routes / d.t_db_part
    d["ngs_part_ok"] = d.t_db_part.notna()

    # FTN charting (2022+): first-read targets, catchable, contested, drops
    if (RAW / f"ftn_{y}.parquet").exists():
        ft = pd.read_parquet(RAW / f"ftn_{y}.parquet", columns=["nflverse_game_id", "nflverse_play_id", "read_thrown", "is_catchable_ball", "is_contested_ball", "is_drop"])
        ft = ft.merge(t[["game_id", "play_id", "receiver_player_id"]], left_on=["nflverse_game_id", "nflverse_play_id"], right_on=["game_id", "play_id"])
        ft["first_read"] = ft.read_thrown.astype(str) == "1"
        fa = ft.groupby(["game_id", "receiver_player_id"]).agg(fr_tgt=("first_read", "sum"), catchable=("is_catchable_ball", "sum"),
                                                              contested=("is_contested_ball", "sum"), drops_ftn=("is_drop", "sum")).reset_index()
        tfr = ft.merge(pb[["game_id", "play_id", "posteam"]], on=["game_id", "play_id"]).groupby(["game_id", "posteam"]).first_read.sum().rename("t_fr").reset_index()
        tfr["posteam"] = fx(tfr.posteam)
        d = d.merge(fa.rename(columns={"receiver_player_id": "player_id"}), on=["game_id", "player_id"], how="left")
        d = d.merge(tfr.rename(columns={"posteam": "team"}), on=["game_id", "team"], how="left")
        for c in ("fr_tgt", "catchable", "contested", "drops_ftn"):
            d[c] = d[c].fillna(0).astype(float)
    # PFR advanced (weekly)
    for k, cols in (("rush", ["rushing_yards_before_contact", "rushing_yards_after_contact", "rushing_broken_tackles"]),
                    ("rec", ["receiving_broken_tackles", "receiving_drop"])):
        pf = pd.read_parquet(RAW / f"pfr_{k}_{y}.parquet")
        pf = pf[pf.game_type == "REG"]
        pf["player_id"] = pf.pfr_player_id.map(PFR2GSIS)
        pf = pf.dropna(subset=["player_id"]).drop_duplicates(["player_id", "week"])
        d = d.merge(pf[["player_id", "week"] + cols], on=["player_id", "week"], how="left")
    pq = pd.read_parquet(RAW / f"pfr_pass_{y}.parquet")
    pq = pq[pq.game_type == "REG"]
    pq["player_id"] = pq.pfr_player_id.map(PFR2GSIS)
    pq = pq.dropna(subset=["player_id"]).drop_duplicates(["player_id", "week"])
    d = d.merge(pq[["player_id", "week", "times_pressured_pct", "passing_bad_throw_pct"]], on=["player_id", "week"], how="left")
    # injuries (pregame report): practice status of the player himself, and Out/Doubtful lists
    ij = pd.read_parquet(RAW / f"inj_{y}.parquet")
    ij = ij[ij.game_type == "REG"]
    ij["team"] = fx(ij.team)
    d = d.merge(ij[["gsis_id", "week", "report_status", "practice_status"]].drop_duplicates(["gsis_id", "week"]).rename(columns={"gsis_id": "player_id"}),
                on=["player_id", "week"], how="left")
    d["dnp_lim"] = d.practice_status.fillna("").str.contains("Did Not|Limited").astype(float)
    d["questionable"] = (d.report_status == "Questionable").astype(float)
    out = ij[ij.report_status.isin(["Out", "Doubtful"])][["gsis_id", "team", "week", "position"]]
    frames.append((d, out))
    print(y, len(d))

# NGS weekly (receiving + rushing + passing), merged by gsis id
ngr = pd.read_parquet(RAW / "ngs_receiving.parquet"); ngr = ngr[(ngr.season_type == "REG") & (ngr.week > 0)]
ngu = pd.read_parquet(RAW / "ngs_rushing.parquet"); ngu = ngu[(ngu.season_type == "REG") & (ngu.week > 0)]
ngp = pd.read_parquet(RAW / "ngs_passing.parquet"); ngp = ngp[(ngp.season_type == "REG") & (ngp.week > 0)]

D = pd.concat([f[0] for f in frames], ignore_index=True)
OUTS = pd.concat([f[1].assign(season=y) for f, y in zip(frames, SEASONS)], ignore_index=True)
D = D.merge(ngr[["season", "week", "player_gsis_id", "avg_separation", "avg_cushion", "avg_yac_above_expectation"]].rename(columns={"player_gsis_id": "player_id"}),
            on=["season", "week", "player_id"], how="left")
D = D.merge(ngu[["season", "week", "player_gsis_id", "rush_yards_over_expected_per_att", "percent_attempts_gte_eight_defenders"]].rename(columns={"player_gsis_id": "player_id"}),
            on=["season", "week", "player_id"], how="left")
D = D.merge(ngp[["season", "week", "player_gsis_id", "avg_time_to_throw", "completion_percentage_above_expectation"]].rename(columns={"player_gsis_id": "player_id"}),
            on=["season", "week", "player_id"], how="left")
D = D.drop_duplicates(["player_id", "season", "week"])

# Vegas / game context (pregame)
g = games.copy(); g["home_team"] = fx(g.home_team); g["away_team"] = fx(g.away_team)
rows = []
for _, x in g.iterrows():
    for side, tm_, op_ in (("h", x.home_team, x.away_team), ("a", x.away_team, x.home_team)):
        sp = x.spread_line if side == "h" else -x.spread_line
        rows.append(dict(season=x.season, week=x.week, team=tm_, it=x.total_line / 2 + sp / 2, spread=sp, total=x.total_line, home=float(side == "h"),
                         rest=x.home_rest if side == "h" else x.away_rest, opp_rest=x.away_rest if side == "h" else x.home_rest,
                         div=float(x.div_game), dome=float(x.roof in ("dome", "closed")), wind=x.wind if x.roof not in ("dome", "closed") else 0.0,
                         temp=x.temp, gametime=x.gametime, weekday=x.weekday, neutral=float(x.location == "Neutral")))
G = pd.DataFrame(rows)
D = D.merge(G, on=["season", "week", "team"], how="left")
D["itr"] = D.it / D.groupby("season").it.transform("mean")

# -------- pregame (prior games, same season) aggregations --------
D = D.sort_values(["player_id", "season", "week"]).reset_index(drop=True)
grp = D.groupby(["player_id", "season"])
D["n_prior"] = grp.cumcount()


def prior_mean(col, k=None):
    s = grp[col].shift()
    g2 = s.groupby([D.player_id, D.season])
    return g2.transform(lambda v: v.expanding().mean()) if k is None else g2.transform(lambda v: v.rolling(k, min_periods=1).mean())


def prior_sum(col, k=None):
    s = grp[col].shift().fillna(0) if col in D else None
    g2 = s.groupby([D.player_id, D.season])
    return g2.cumsum() if k is None else g2.transform(lambda v: v.rolling(k, min_periods=1).sum())


def ratio(num, den, k=None):
    a, b = prior_sum(num, k), prior_sum(den, k)
    return a / b.replace(0, np.nan)


D["ntd_act"] = D.pts - D.atd
for c in ("pts", "recyd", "rec", "rushyd", "x_ntd", "x_td", "x_recyd", "x_rec", "x_rushyd", "ntd_act"):
    D[f"{c}_avg"] = prior_mean(c); D[f"{c}_l4"] = prior_mean(c, 4)
# usage shares
for c in ("tsh", "ash", "wopr", "snap", "csh", "route_pct"):
    D[f"{c}_avg"] = prior_mean(c); D[f"{c}_l3"] = prior_mean(c, 3); D[f"{c}_l1"] = prior_mean(c, 1)
D["tsh_l4"] = prior_mean("tsh", 4)
D["tprr_avg"] = ratio("tgt", "routes"); D["tprr_l3"] = ratio("tgt", "routes", 3)
D["yprr_avg"] = ratio("recyd", "routes"); D["yprr_l3"] = ratio("recyd", "routes", 3)
D["routes_pg"] = prior_mean("routes")
# in-season route PROXY: snaps x team dropback rate (what we can build with 2026 data: snap_counts + pbp)
D["db_rate"] = D.t_db / D.t_plays
D["proxy_routes"] = D.snaps * D.db_rate
D["proxy_rp_avg"] = prior_mean("snap") * prior_mean("db_rate")
D["proxy_tprr_avg"] = ratio("tgt", "proxy_routes"); D["proxy_tprr_l3"] = ratio("tgt", "proxy_routes", 3)
D["proxy_yprr_avg"] = ratio("recyd", "proxy_routes")
D["tgt_per_snap_avg"] = ratio("tgt", "snaps")
D["adot_avg"] = ratio("airyd", "tgt"); D["racr_avg"] = ratio("recyd", "airyd")
D["ez_sh"] = ratio("ez_tgt", "t_tgts"); D["i10_tsh"] = ratio("i10_tgt", "i10p"); D["rz_tsh"] = ratio("rz_tgt", "rzp")
D["gl_csh"] = ratio("gl_car", "i10p"); D["i10_csh"] = ratio("i10_car", "i10p"); D["rz_csh"] = ratio("rz_car", "rzp")
D["deep_rate"] = ratio("deep_tgt", "tgt")
if "fr_tgt" in D:
    D["fr_sh"] = ratio("fr_tgt", "t_fr"); D["catchable_rate"] = ratio("catchable", "tgt"); D["contested_rate"] = ratio("contested", "tgt")
D["ybc_att"] = ratio("rushing_yards_before_contact", "car"); D["yac_att"] = ratio("rushing_yards_after_contact", "car")
D["btk_touch"] = (prior_sum("rushing_broken_tackles") + prior_sum("receiving_broken_tackles")) / (prior_sum("car") + prior_sum("rec")).replace(0, np.nan)
D["drop_rate"] = ratio("receiving_drop", "tgt")
D["yac_rec"] = ratio("yac", "rec"); D["fd_tgt"] = ratio("rec_fd", "tgt"); D["rush_fd_car"] = ratio("rush_fd", "car")
for c in ("avg_separation", "avg_cushion", "avg_yac_above_expectation", "rush_yards_over_expected_per_att", "percent_attempts_gte_eight_defenders",
          "avg_time_to_throw", "completion_percentage_above_expectation", "times_pressured_pct", "passing_bad_throw_pct", "cpoe"):
    D[f"{c}_avg"] = prior_mean(c)
D["snap_trend"] = D.snap_l3 - D.snap_avg
D["tsh_trend"] = D.tsh_l3 - D.tsh_avg
D["route_trend"] = D.route_pct_l3 - D.route_pct_avg

# team-level, prior games of the team this season
TM = D.drop_duplicates(["season", "team", "week"])[["season", "team", "week", "t_plays", "t_proe", "t_neu_pass", "t_sec_play", "t_press", "t_sack", "t_nh", "rzp"]].sort_values(["season", "team", "week"])
tg = TM.groupby(["season", "team"])
for c in ("t_plays", "t_proe", "t_neu_pass", "t_sec_play", "t_press", "t_sack", "t_nh", "rzp"):
    TM[c + "_avg"] = tg[c].transform(lambda v: v.shift().expanding().mean())
D = D.merge(TM[["season", "team", "week"] + [c for c in TM.columns if c.endswith("_avg")]], on=["season", "team", "week"], how="left")
# opponent defense, prior games this season
DF = D.drop_duplicates(["season", "opponent_team", "week"])[["season", "opponent_team", "week", "d_expl", "d_epa", "d_press", "d_sack", "d_ypa"]].sort_values(["season", "opponent_team", "week"])
dg = DF.groupby(["season", "opponent_team"])
for c in ("d_expl", "d_epa", "d_press", "d_sack", "d_ypa"):
    DF[c + "_avg"] = dg[c].transform(lambda v: v.shift().expanding().mean())
D = D.merge(DF[["season", "opponent_team", "week"] + [c + "_avg" for c in ("d_expl", "d_epa", "d_press", "d_sack", "d_ypa")]], on=["season", "opponent_team", "week"], how="left")

# matchup factor (schedule-adjusted points allowed, prior weeks only; same idea as dvp_upto in history_backtest.py)
D = D.copy()
D["resid"] = D.pts - D.pts_avg
mf = []
for (y, pos), sub in D.groupby(["season", "position"]):
    agg = sub[sub.n_prior >= 3].groupby(["opponent_team", "week"]).agg(r=("resid", "sum"), tot=("pts", "sum")).reset_index()
    for w in range(1, 19):
        pr = agg[agg.week < w]
        if pr.empty:
            continue
        gav = pr.tot.mean()
        s = pr.groupby("opponent_team").r.agg(["sum", "count"])
        v = (s["count"] / (s["count"] + 4)) * (s["sum"] / s["count"]) / max(1.0, gav)
        mf.append(pd.DataFrame({"season": y, "position": pos, "week": w, "opponent_team": v.index, "mf": v.values}))
D = D.merge(pd.concat(mf), on=["season", "position", "week", "opponent_team"], how="left")
D["mf"] = D.mf.fillna(0)

# previous season ppg (prior)
ly = D.groupby(["player_id", "season"]).agg(ly_ppg=("pts", "mean"), ly_g=("pts", "size"), ly_tsh=("tsh", "mean"), ly_route=("route_pct", "mean")).reset_index()
ly["season"] += 1
D = D.merge(ly, on=["player_id", "season"], how="left")

# teammates out (pregame injury report Out/Doubtful): vacated target share / carry share of those teammates (their prior avg this season)
OUTS = OUTS.rename(columns={"gsis_id": "player_id"})
D["tsh_cum"] = grp.tsh.transform(lambda v: v.expanding().mean()); D["csh_cum"] = grp.csh.transform(lambda v: v.fillna(0).expanding().mean())
share = D[["player_id", "season", "week", "team", "tsh_cum", "csh_cum", "position"]].rename(columns={"tsh_cum": "tsh_avg", "csh_cum": "csh_avg"})
o = OUTS.merge(share.drop(columns=["position", "team"]).rename(columns={"week": "week_s"}).sort_values("week_s"), on=["player_id", "season"], how="inner")
o = o[o.week_s < o.week].sort_values("week_s").drop_duplicates(["player_id", "season", "week"], keep="last")  # his latest share before that week
# use the share as of his last game before the out week
vt = (o.groupby(["season", "week", "team"]).agg(vac_tsh=("tsh_avg", lambda v: v.fillna(0).sum()), vac_csh=("csh_avg", lambda v: v.fillna(0).sum())).reset_index())
D = D.merge(vt, on=["season", "week", "team"], how="left")
D[["vac_tsh", "vac_csh"]] = D[["vac_tsh", "vac_csh"]].fillna(0)
# opposing defensive starters out: sum of their defensive snap share (DB vs front)
D["early"] = D.gametime.fillna("").str.startswith(("09", "13"))
D.to_parquet(OUT)
print("rows", len(D), "cols", len(D.columns))
