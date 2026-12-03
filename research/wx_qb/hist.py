"""History 2009-2025: QB / passing-game weather effects vs pre-game expectation.
Rows = team-game offense (main QB = most dropbacks), outdoor games with ERA5 weather (research/rain_props/wx_games.csv).
Expectation = this QB's own season-to-date per-game mean with this team (>=3 prior games), or for rates the prior-season-to-date rate.
Effect = (sum actual / sum expected in group) / (same in 'normal' games) - 1, 95% CI = bootstrap over games. Volume stats also line-adjusted
(expected x team implied points / its season-to-date implied points). Era split 09-15 / 16-20 / 21-25.
  python -I research/wx_qb/hist.py  -> hist.json, rows.parquet
"""
import json, pathlib, sys
import numpy as np, pandas as pd
HERE = pathlib.Path(__file__).parent; ROOT = HERE.parents[1]
sys.path.insert(0, str(ROOT / "research/rain_props"))
from hist_effects import labels
rng = np.random.default_rng(11)

VOL = ["att", "cmp", "pyds", "ptd", "int", "sack", "db", "scr", "scr_yds", "qb_rush", "qb_rush_yds", "qb_rtd", "qb_fum", "qb_fuml", "pfd", "cmp_long",
       "h1_pyds", "h2_pyds", "deep_att", "yac", "hit"]
# rate name -> (numerator, denominator)
RATE = {"cmp_pct": ("cmp", "att"), "ypa": ("pyds", "att"), "adot": ("ay", "ay_att"), "deep_share": ("deep_att", "att"), "deep_cmp": ("deep_cmp", "deep_att"),
        "mid_cmp": ("mid_cmp", "mid_att"), "sh_cmp": ("sh_cmp", "sh_att"), "bh_share": ("bh_att", "att"), "yac_pc": ("yac", "cmp"), "sack_rate": ("sack", "db"),
        "scr_rate": ("scr", "db"), "int_rate": ("int", "att"), "td_rate": ("ptd", "att"), "pfd_rate": ("pfd", "att"), "hit_rate": ("hit", "db"),
        "pass_rate": ("pp_s", "plays"), "proe": ("pp_s", "xp_s"), "neu_pass": ("neu_p", "neu_n"), "trail_pass": ("tr_p", "tr_n"), "lead_pass": ("ld_p", "ld_n"),
        "shotgun": ("sg", "plays"), "nohuddle": ("nh", "plays"), "mid_loc": ("mid_loc", "loc_n"), "cmp_vs_cp": ("cmp", "cp_s"),
        "pa": ("pa", "ftn_db"), "screen": ("scrn", "ftn_db"), "oop": ("oop", "ftn_db"), "throwaway": ("ta", "ftn_db"), "int_worthy": ("iw", "ftn_db"),
        "drop": ("drop", "cmp"), "blitz": ("blitz", "ftn_db"), "ypdb": ("pyds", "db"), "h1_share": ("h1_pyds", "pyds")}
INDOOR = {"ARI", "ATL", "DAL", "DET", "HOU", "IND", "LV", "LA", "LAC", "MIN", "NO"}   # current; pre-2020 LA/LAC outdoors, LV was OAK
WARM = {"MIA", "TB", "JAX", "SD", "LAC", "SF", "OAK", "LA", "CAR"}


def indoor_team(team, season):
    if team in ("LA", "LAC"):
        return season >= 2020
    if team == "STL":
        return True
    return team in INDOOR


def warm_team(team, season):
    if team in ("LA", "LAC"):
        return season < 2020
    return team in WARM


def load():
    T = pd.read_parquet(HERE / "tg.parquet")
    T = T[T.stype.isin(["REG", "POST"])].copy()
    T = T.sort_values(["season", "week"])
    for c in ["pa", "scrn", "oop", "ta", "iw", "drop", "catchable", "blitz", "ftn_db"]:
        if c not in T:
            T[c] = np.nan
    T["pp_s"] = T.pp_s.astype(float)
    # QB key and season-to-date expectations (own QB with this team)
    T["key"] = T.qb_id.astype(str) + "|" + T.team + "|" + T.season.astype(str)
    T["qbshare"] = T.qb_db / T.db.clip(lower=1)
    base = sorted(set(VOL) | {n for n, d in RATE.values()} | {d for n, d in RATE.values()})
    g = T.groupby("key")
    for c in base:
        T["P_" + c] = g[c].transform(lambda s: s.shift().expanding().sum())
    T["n_prior"] = g.cumcount()
    for c in VOL:
        T["e_" + c] = T["P_" + c] / T.n_prior.replace(0, np.nan)
    for r, (n, d) in RATE.items():
        T["er_" + r] = T["P_" + n] / T["P_" + d].replace(0, np.nan)
    # team implied points ratio
    G = pd.read_csv("/home/claude/rpdata/games.csv"); G = G[G.season >= 2009]
    G["ih"] = (G.total_line + G.spread_line) / 2; G["ia"] = (G.total_line - G.spread_line) / 2
    t = pd.concat([G[["game_id", "season", "week", "home_team", "ih", "spread_line"]].set_axis(["game_id", "season", "week", "team", "imp", "spr"], axis=1),
                   G[["game_id", "season", "week", "away_team", "ia", "spread_line"]].set_axis(["game_id", "season", "week", "team", "imp", "spr"], axis=1).assign(spr=lambda x: -x.spr)])
    t = t.sort_values(["team", "season", "week"])
    t["imp_avg"] = t.groupby(["team", "season"]).imp.transform(lambda s: s.shift().expanding().mean())
    t["imp_ratio"] = (t.imp / t.imp_avg).clip(0.6, 1.5).fillna(1.0)
    T = T.merge(t[["game_id", "team", "imp", "imp_ratio", "spr"]], on=["game_id", "team"], how="left")   # spr>0 = team favored by spr
    T = T.merge(G[["game_id", "surface", "roof", "gametime", "div_game"]], on="game_id", how="left")
    W = pd.read_csv(ROOT / "research/rain_props/wx_games.csv"); L = labels(W); W = pd.concat([W, L], axis=1)
    snow = W.snow
    dry = (W.precip_mm < 0.3) & ~snow
    W["cold32"] = dry & (W.temp < 32) & (W.wind < 15); W["cold40"] = dry & (W.temp < 40) & (W.temp >= 32) & (W.wind < 15)
    W["cold20"] = dry & (W.temp < 20)
    W["gusty"] = dry & (W.wind < 12) & (W.gust >= 30)
    W["wind15_dry"] = (W.wind >= 15) & dry
    W["wind12_15"] = (W.wind >= 12) & (W.wind < 15) & dry
    W["rain_cold"] = W.rain & (W.temp < 45)
    W["rain_warm"] = W.rain & (W.temp >= 60)
    W["rain_int"] = W.rain & (W.precip_max >= 2)          # heavy hourly burst
    W["rain_steady"] = W.rain & (W.precip_max < 1.5)
    W["bad_all"] = W.rain | (W.wind >= 15) | snow
    keep = ["game_id", "precip_mm", "precip_max", "wind", "gust", "temp", "total_line", "spread_line"]
    flags = list(L.columns) + ["cold32", "cold40", "cold20", "gusty", "wind15_dry", "wind12_15", "rain_cold", "rain_warm", "rain_int", "rain_steady", "bad_all"]
    T = T.merge(W[keep + flags], on="game_id", how="inner")
    T["era"] = pd.cut(T.season, [2008, 2015, 2020, 2025], labels=["09-15", "16-20", "21-25"]).astype(str)
    T["indoor_t"] = [indoor_team(a, b) for a, b in zip(T.team, T.season)]
    T["warm_t"] = [warm_team(a, b) for a, b in zip(T.team, T.season)]
    T["turf"] = ~T.surface.fillna("grass").str.strip().isin(["grass", "dessograss"])
    return T, flags


def eff(df, a_col, e_col, grp, B=300, base="normal"):
    x = df[[a_col, e_col, "game_id", grp, base]].dropna()
    x = x[np.isfinite(x[e_col])]
    def gs(m):
        z = x[m].groupby("game_id")[[a_col, e_col]].sum(); return z[a_col].values, z[e_col].values
    an, en = gs(x[base]); aw, ew = gs(x[grp])
    if len(aw) < 8 or en.sum() <= 0 or ew.sum() <= 0:
        return None
    rn, rw = an.sum() / en.sum(), aw.sum() / ew.sum()
    bs = []
    for _ in range(B):
        i = rng.integers(0, len(an), len(an)); j = rng.integers(0, len(aw), len(aw))
        bs.append((aw[j].sum() / ew[j].sum()) / (an[i].sum() / en[i].sum()) - 1)
    lo, hi = np.percentile(bs, [2.5, 97.5])
    return {"eff": round(100 * (rw / rn - 1), 1), "lo": round(100 * lo, 1), "hi": round(100 * hi, 1), "n": len(aw)}


def prep_cols(T, stat, adj=False):
    """returns (a_col, e_col) added to T"""
    if stat in RATE:
        n, d = RATE[stat]
        T["_a"] = T[n]; T["_e"] = T["er_" + stat] * T[d]
    else:
        T["_a"] = T[stat]; T["_e"] = T["e_" + stat] * (T.imp_ratio if adj else 1)
    return "_a", "_e"


def run(T, stat, grp, adj=False, era=True, B=300):
    a, e = prep_cols(T, stat, adj)
    r = eff(T, a, e, grp, B)
    if r and era:
        r["era"] = {}
        for er in ["09-15", "16-20", "21-25"]:
            z = T[T.era == er]
            rr = eff(z, a, e, grp, 100)
            r["era"][er] = rr["eff"] if rr else None
    return r


def main():
    T, flags = load()
    T.to_parquet(HERE / "rows.parquet")
    H = T[(T.season <= 2025) & (T.n_prior >= 3) & (T.qbshare >= 0.8) & (T.e_att >= 20)].copy()
    print("rows", len(H), {f: int(H.groupby("game_id")[f].first().sum()) for f in flags})
    res = {}
    groups = ["rain", "heavy_rain", "light_rain", "rain_wind10", "wind10_15", "wind15_dry", "wind20", "gusty", "snow", "cold40", "cold32", "cold20",
              "rain_cold", "rain_warm", "rain_int", "rain_steady"]
    for st in VOL + list(RATE):
        for g in groups:
            r = run(H, st, g, era=g in ("rain", "wind15_dry", "snow", "cold32"))
            if r:
                if st in VOL and st not in ("int", "sack"):
                    ra = run(H, st, g, adj=True, era=False, B=150)
                    if ra:
                        r["adj"] = ra["eff"]; r["adj_ci"] = [ra["lo"], ra["hi"]]
                res[f"{st}|{g}"] = r
        print(st, {g: (res.get(f"{st}|{g}") or {}).get("eff") for g in ["rain", "wind15_dry", "snow", "cold32"]}, flush=True)
    (HERE / "hist.json").write_text(json.dumps(res, indent=0))


if __name__ == "__main__":
    main()
