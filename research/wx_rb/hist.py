"""History 2009-2025: run game / RB / game script in bad weather vs pre-game expectation.
Expectation = team's (or player's) season-to-date mean of the stat (>=3 prior games, no info from the game itself).
Model: Poisson GLM  y ~ offset(log expectation) + [team spread + total + home  (line-adjusted)] + weather category dummies,
standard errors clustered by game. Effect = exp(coef)-1 vs normal outdoor games (normal = <0.3mm, wind<10, temp>=35).
Weather categories (mutually exclusive, measured ERA5 in game window, wx_games.csv; outdoor stadiums only):
  light 0.5-2mm | rain 2-4mm | heavy >=4mm | wind10_15 dry | wind15 dry (>=15 mph, <0.5mm) | snow | cold (<=32F dry calm)
  plus pooled: rain_any = rain|heavy (>=2mm), and rain_any split by wind (rain_calm / rain_wind).
  python -I research/wx_rb/hist.py   -> hist.json
"""
import json, pathlib, sys, warnings
import numpy as np, pandas as pd
import statsmodels.api as sm
warnings.filterwarnings("ignore")
HERE = pathlib.Path(__file__).parent; RAW = pathlib.Path("/home/claude/wxrb_raw")
W = pd.read_csv(HERE.parent / "rain_props" / "wx_games.csv")
G = pd.read_csv("/home/claude/rpdata/games.csv"); G = G[G.season >= 2009]


def cats(w):
    snow = (w.snow_cm >= 0.5) | ((w.temp <= 33) & (w.precip_mm >= 1))
    c = pd.Series("other", index=w.index)
    c[(w.precip_mm < 0.3) & (w.wind < 10) & ~snow & (w.temp >= 35)] = "normal"
    c[(w.precip_mm < 0.3) & (w.wind < 10) & ~snow & (w.temp <= 32)] = "cold"
    c[(w.precip_mm < 0.5) & (w.wind >= 10) & (w.wind < 15) & ~snow] = "wind10_15"
    c[(w.precip_mm < 0.5) & (w.wind >= 15) & ~snow] = "wind15"
    c[(w.precip_mm >= 0.5) & (w.precip_mm < 2) & ~snow] = "light"
    c[(w.precip_mm >= 2) & (w.precip_mm < 4) & ~snow] = "rain"
    c[(w.precip_mm >= 4) & ~snow] = "heavy"
    c[snow] = "snow"
    return c


W["cat"] = cats(W)
W["rain_wind"] = (W.precip_mm >= 2) & (W.wind >= 10)
CATS = ["light", "rain", "heavy", "wind10_15", "wind15", "snow", "cold"]


def team_frame():
    T = pd.read_parquet(RAW / "team_games.parquet").rename(columns={"posteam": "team"})
    T["ypc_num"] = T.rb_rush_yds
    T = T.sort_values(["team", "season", "week"])
    num = [c for c in T.columns if c not in ("game_id", "season", "week", "team")]
    g = T.groupby(["team", "season"])
    for c in num:
        T["e_" + c] = g[c].transform(lambda s: s.shift().expanding().mean())
    T["nprior"] = g.cumcount()
    # opponent run defense: season-to-date rush yds allowed per RB carry
    opp = T[["game_id", "team", "rb_rush_yds", "rb_runs", "season", "week"]].copy()
    gm = G.set_index("game_id")
    opp["def"] = np.where(opp.team == opp.game_id.map(gm.home_team), opp.game_id.map(gm.away_team), opp.game_id.map(gm.home_team))
    opp = opp.sort_values(["def", "season", "week"])
    gd = opp.groupby(["def", "season"])
    opp["d_ypc"] = gd.rb_rush_yds.transform(lambda s: s.shift().expanding().sum()) / gd.rb_runs.transform(lambda s: s.shift().expanding().sum())
    T = T.merge(opp[["game_id", "def", "d_ypc"]].rename(columns={"def": "opp"}).assign(team=None).drop(columns="team"), how="left", left_on=["game_id"], right_on=["game_id"]) \
        if False else T
    # map opponent ypc allowed: defense team = opponent of T.team
    T["opp"] = np.where(T.team == T.game_id.map(gm.home_team), T.game_id.map(gm.away_team), T.game_id.map(gm.home_team))
    T = T.merge(opp[["game_id", "def", "d_ypc"]], how="left", left_on=["game_id", "opp"], right_on=["game_id", "def"]).drop(columns="def")
    return add_game(T)


def add_game(T):
    gm = G.set_index("game_id")
    T["home"] = (T.team == T.game_id.map(gm.home_team)).astype(int)
    T["spread"] = np.where(T.home == 1, T.game_id.map(gm.spread_line), -T.game_id.map(gm.spread_line))  # + = team favored
    T["total_line"] = T.game_id.map(gm.total_line)
    T["surface"] = T.game_id.map(gm.surface).fillna("").str.strip()
    T["grass"] = T.surface.isin(["grass", "dessograss"]).astype(int)
    # team's home roof: dome/closed/retractable teams
    hr = G[G.game_type == "REG"].groupby(["home_team", "season"]).roof.agg(lambda s: s.mode().iloc[0])
    T["dome_team"] = [hr.get((t, s), "outdoors") in ("dome", "closed", "open") for t, s in zip(T.team, T.season)]
    T = T.merge(W[["game_id", "cat", "rain_wind", "precip_mm", "wind", "temp", "home"]].rename(columns={"home": "stad"}), on="game_id", how="inner")
    T["era"] = pd.cut(T.season, [2008, 2015, 2020, 2025], labels=["09-15", "16-20", "21-25"]).astype(str)
    return T


def fit(d, y, off, extra=(), adj=True, pooled=False):
    """returns {cat: (eff%, lo, hi, n_games)}"""
    d = d[d[off].notna() & (d[off] > 0) & d[y].notna() & d.cat.isin(["normal"] + CATS)].copy()
    if pooled:
        d["cat"] = d.cat.replace({"rain": "rain_any", "heavy": "rain_any"})
    cs = [c for c in (["rain_any"] if pooled else []) + CATS if c in d.cat.values and c not in (("rain", "heavy") if pooled else ())]
    X = pd.DataFrame({c: (d.cat == c).astype(float) for c in cs}, index=d.index)
    if adj:
        X["spread"] = d.spread.fillna(0); X["total"] = d.total_line.fillna(d.total_line.mean()) - 44; X["home"] = d.home
    for e in extra:
        X[e] = d[e].astype(float)
    X = X.loc[:, X.std() > 0]
    X = sm.add_constant(X, has_constant="add")
    try:
        m = sm.GLM(d[y].astype(float), X, family=sm.families.Poisson(), offset=np.log(d[off].astype(float))).fit(cov_type="cluster", cov_kwds={"groups": pd.factorize(d.game_id)[0]})
    except Exception as ex:
        return {"err": str(ex)}
    out = {}
    for c in cs + list(extra):
        if c not in m.params:
            continue
        b, s = m.params[c], m.bse[c]
        n = d[d.cat == c].game_id.nunique() if c in cs else int(d[c].sum())
        out[c] = [round(100 * (np.exp(b) - 1), 1), round(100 * (np.exp(b - 1.96 * s) - 1), 1), round(100 * (np.exp(b + 1.96 * s) - 1), 1), n]
    out["_base"] = round(float(d[d.cat == "normal"][y].sum() / d[d.cat == "normal"][off].sum()), 3)
    return out


def run_team(T, R):
    T = T[(T.nprior >= 3)]
    res = {}
    stats = {  # y : offset
        "plays": "e_plays", "runs": "e_runs", "rb_runs": "e_rb_runs", "dropbacks": "e_dropbacks", "qb_runs": "e_qb_runs", "designed_qb": "e_designed_qb",
        "rush_yds": "e_rush_yds", "rb_rush_yds": "e_rb_rush_yds", "rush_td": "e_rush_td", "rb_rush_td": "e_rb_rush_td",
        "rb_targets": "e_rb_targets", "rb_rec": "e_rb_rec", "rb_recyds": "e_rb_recyds", "rz5": "e_rz5", "fumbles_lost": "e_fumbles_lost",
        "top": "e_top", "drives": "e_drives", "h1_runs": "e_h1_runs", "h2_runs": "e_h2_runs", "h2_rb_runs": "e_h2_rb_runs", "h1_rb_runs": "e_h1_rb_runs",
        "truerun": "xrun",  # rush rate over expected (xpass model: down/dist/score/time, no weather)
        "n_runs": "n_plays_x",  # neutral-situation run count given neutral plays * team's season run share in neutral
        "short_tgt": "e_short_tgt"}
    T = T.copy()
    T["n_plays_x"] = T.n_plays * (T.e_n_runs / T.e_n_plays)
    T["rbypc_off"] = T.rb_runs * (T.e_rb_rush_yds / T.e_rb_runs)
    T["rbshare_off"] = T.runs * (T.e_rb_runs / T.e_runs)
    stats["rb_rush_yds|per_carry"] = "rbypc_off"
    stats["rb_runs|share_of_runs"] = "rbshare_off"
    for y, off in stats.items():
        yy = y.split("|")[0]
        r = {"adj": fit(T, yy, off), "raw": fit(T, yy, off, adj=False), "pooled": fit(T, yy, off, pooled=True)}
        r["era"] = {e: {k: v for k, v in fit(T[T.era == e], yy, off, pooled=True).items() if k in ("rain_any", "wind15", "snow")} for e in ["09-15", "16-20", "21-25"]}
        res["team|" + y] = r
    # rain x wind
    TT = T.copy(); TT.loc[TT.cat.isin(["rain", "heavy"]), "cat"] = np.where(TT.loc[TT.cat.isin(["rain", "heavy"]), "rain_wind"], "rain_wind", "rain_calm")
    for y in ["runs", "rb_runs", "rb_rush_yds", "plays", "truerun", "rb_recyds", "rb_rec"]:
        off = stats.get(y, "e_" + y)
        res["team_rw|" + y] = fit2(TT, y, off, ["rain_wind", "rain_calm", "light", "wind15", "snow"])
    # interactions: subgroups with rain_any
    subs = {"fav7": T.spread >= 7, "fav3_7": T.spread.between(3, 6.9), "pickem": T.spread.abs() < 3, "dog3_7": T.spread.between(-6.9, -3), "dog7": T.spread <= -7,
            "dome_team_away": T.dome_team & (T.home == 0), "outdoor_team": ~T.dome_team, "grass": T.grass == 1, "turf": T.grass == 0,
            "opp_weakD": T.d_ypc >= T.d_ypc.quantile(0.67), "opp_strongD": T.d_ypc <= T.d_ypc.quantile(0.33),
            "runheavy": (T.e_runs / T.e_plays) >= 0.45, "passheavy": (T.e_runs / T.e_plays) <= 0.38}
    for nm, m in subs.items():
        for y in ["runs", "rb_runs", "rb_rush_yds", "h2_runs", "rb_rush_yds|per_carry", "plays", "truerun"]:
            yy = y.split("|")[0]
            res[f"team_sub|{nm}|{y}"] = {k: v for k, v in fit(T[m], yy, stats[y], pooled=True).items() if k in ("rain_any", "wind15", "snow", "_base", "light")}
    return res


def fit2(d, y, off, cs):
    d = d[d[off].notna() & (d[off] > 0) & d.cat.isin(["normal"] + cs)]
    X = pd.DataFrame({c: (d.cat == c).astype(float) for c in cs}, index=d.index)
    X["spread"] = d.spread.fillna(0); X["total"] = d.total_line.fillna(44) - 44; X["home"] = d.home
    m = sm.GLM(d[y].astype(float), sm.add_constant(X), family=sm.families.Poisson(), offset=np.log(d[off].astype(float))).fit(cov_type="cluster", cov_kwds={"groups": pd.factorize(d.game_id)[0]})
    return {c: [round(100 * (np.exp(m.params[c]) - 1), 1), round(100 * (np.exp(m.params[c] - 1.96 * m.bse[c]) - 1), 1), round(100 * (np.exp(m.params[c] + 1.96 * m.bse[c]) - 1), 1), d[d.cat == c].game_id.nunique()] for c in cs}


def rb_frame(T):
    R = pd.read_parquet(RAW / "rb_games.parquet")
    R = R.sort_values(["pid", "season", "week"])
    R["touch"] = R.car + R.rec
    # team RB carries this game, team context
    tc = R.groupby(["game_id", "team"]).car.sum().rename("team_rbcar")
    R = R.merge(tc, left_on=["game_id", "team"], right_index=True)
    R["share"] = R.car / R.team_rbcar.replace(0, np.nan)
    g = R.groupby(["pid", "season"])
    for c in ["car", "ryds", "rtd", "inside", "outside", "in_yds", "out_yds", "long", "r10", "r20", "rz5", "rz10", "succ", "h2car", "stuff", "tgt", "rec", "recyds", "fum", "fuml", "touch", "share"]:
        R["e_" + c] = g[c].transform(lambda s: s.shift().expanding().mean())
    R["nprior"] = g.cumcount()
    R["fum_rate"] = g.fum.transform(lambda s: s.shift().expanding().sum()) / g.touch.transform(lambda s: s.shift().expanding().sum())
    R = R[(R.nprior >= 3)]
    # team context columns
    R = add_game(R)
    # roles: by player's season-to-date share of team RB carries
    R["role"] = np.select([R.e_share >= 0.60, R.e_share >= 0.40, R.e_share >= 0.20], ["bellcow", "lead", "rb2"], "rb3")
    R["wt"] = np.select([R.weight >= 225, R.weight <= 205], ["power", "light"], "mid")
    return R


def run_rb(R):
    R = R.copy()
    res = {}
    R["off_ypc"] = R.car * (R.e_ryds / R.e_car)
    R["off_in"] = R.car * (R.e_inside / R.e_car)
    R["off_r10"] = R.car * (R.e_r10 / R.e_car).clip(0.01)
    R["off_r20"] = R.car * (R.e_r20 / R.e_car).clip(0.005)
    R["off_stuff"] = R.car * (R.e_stuff / R.e_car).clip(0.01)
    R["off_fum"] = R.touch * 0.0100
    R["off_rtd_rz"] = R.rz5 * 0.40
    lg = {"car": "e_car", "ryds": "e_ryds", "rtd": "e_rtd", "rz5": "e_rz5", "rz10": "e_rz10", "tgt": "e_tgt", "rec": "e_rec", "recyds": "e_recyds",
          "share": "e_share", "long": "e_long", "h2car": "e_h2car", "fum": "off_fum", "inside": "off_in", "ryds|ypc": "off_ypc", "r10|rate": "off_r10",
          "r20|rate": "off_r20", "stuff|rate": "off_stuff", "rtd|per_rz5": "off_rtd_rz", "touch": "e_touch"}
    base = R[R.e_car >= 8]
    for y, off in lg.items():
        yy = y.split("|")[0]
        d = base if yy != "rtd" or "rz" not in y else base[base.rz5 > 0]
        r = {"adj": fit(d, yy, off), "raw": fit(d, yy, off, adj=False), "pooled": fit(d, yy, off, pooled=True)}
        r["era"] = {e: {k: v for k, v in fit(d[d.era == e], yy, off, pooled=True).items() if k in ("rain_any", "wind15", "snow")} for e in ["09-15", "16-20", "21-25"]}
        res["rb|" + y] = r
    # subgroups
    subs = {"bellcow": R.role == "bellcow", "lead": R.role == "lead", "rb2": R.role == "rb2", "rb3": R.role == "rb3",
            "power": (R.wt == "power") & (R.e_car >= 8), "light": (R.wt == "light") & (R.e_car >= 8),
            "fumbleprone": (R.fum_rate >= 0.02) & (R.e_car >= 8), "fav7": (R.spread >= 7) & (R.e_car >= 8), "dog7": (R.spread <= -7) & (R.e_car >= 8),
            "highrec": (R.e_tgt >= 4), "lowrec": (R.e_tgt < 2) & (R.e_car >= 8)}
    for nm, m in subs.items():
        for y in ["car", "ryds", "ryds|ypc", "share", "recyds", "rec", "tgt", "rtd", "fum", "long"]:
            yy = y.split("|")[0]
            res[f"rb_sub|{nm}|{y}"] = {k: v for k, v in fit(R[m], yy, lg[y], pooled=True).items() if k in ("rain_any", "wind15", "snow", "light", "_base")}
    # Prop-style: share of lead-back games UNDER their season avg rush yds / rec yds, rain vs normal (proxy hit rate at a fair line)
    b = R[R.e_car >= 12].copy()
    b["c2"] = b.cat.replace({"rain": "rain_any", "heavy": "rain_any"})
    hr = {}
    for st in ["ryds", "car", "recyds", "rec", "long"]:
        b["u"] = (b[st] < b["e_" + st]).astype(float)
        hr[st] = b.groupby("c2").u.agg(["mean", "size"]).round(3).to_dict("index")
    res["rb_under_rate_vs_avg"] = hr
    # distribution: median ratio for ryds (skew check)
    res["rb_median_ratio_ryds"] = b.assign(r=b.ryds / b.e_ryds).groupby("c2").r.median().round(3).to_dict()
    return res


def main():
    T = team_frame()
    R = rb_frame(T)
    out = {}
    out.update(run_team(T, R))
    out.update(run_rb(R))
    out["_n"] = {"team_games": int(T.game_id.nunique()), "cats": W.cat.value_counts().to_dict()}
    json.dump(out, open(HERE / "hist.json", "w"), indent=0)
    R.to_parquet(RAW / "rb_frame.parquet"); T.to_parquet(RAW / "team_frame.parquet")
    print("ok")


if __name__ == "__main__":
    main()
