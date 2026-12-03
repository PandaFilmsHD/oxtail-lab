"""History test 2009-2025: how much does weather move each player stat vs the player's pre-game expectation?
Expectation = player's season-to-date mean of that stat (>=3 prior games this season, regular+post season, no info from the game itself).
Effect   = (sum actual / sum expected in weather games) / (same ratio in normal outdoor games) - 1, 95% CI by bootstrapping games.
Underrate = share of player-games finishing below their expectation (a proxy for 'under' hitting at a fair line), vs normal.
Also a 'line-adjusted' effect: expectation scaled by the team's implied points this game / its season-to-date avg implied points, i.e. how much
of the drop is NOT already explained by the betting total/spread (what the market already knows).
Weather labels from wx_games.csv (ERA5 measured, kickoff hour + 3h):
  rain   = precip >= 2.0 mm over the 4 game hours, not snow    heavy = >= 4 mm    light = 0.5-2 mm
  snow   = snowfall >= 0.5 cm, or temp <= 33F with >= 1 mm precip
  wind10/15/20 = mean 10m wind >= 10/15/20 mph (dry: precip < 0.5)     rainwind = rain and wind >= 10
  normal = precip < 0.3 mm, wind < 10, no snow, temp >= 35F
  python research/rain_props/hist_effects.py    -> hist_effects.json
"""
import os, json, pathlib
import numpy as np, pandas as pd
HERE = pathlib.Path(__file__).parent
RP = pathlib.Path(os.environ.get("RPDATA", "/home/claude/rpdata"))
rng = np.random.default_rng(7)


def labels(w):
    if os.environ.get("WINDSRC") == "sched":   # stadium-reported wind from the schedule instead of ERA5
        w = w.assign(wind=w.sched_wind.fillna(w.wind))
    snow = (w.snow_cm >= 0.5) | ((w.temp <= 33) & (w.precip_mm >= 1))
    L = {"normal": (w.precip_mm < 0.3) & (w.wind < 10) & ~snow & (w.temp >= 35),
         "light_rain": (w.precip_mm >= 0.5) & (w.precip_mm < 2) & ~snow,
         "rain": (w.precip_mm >= 2) & ~snow, "heavy_rain": (w.precip_mm >= 4) & ~snow,
         "rain_calm": (w.precip_mm >= 2) & ~snow & (w.wind < 10), "rain_wind10": (w.precip_mm >= 2) & ~snow & (w.wind >= 10),
         "wind10_15": (w.wind >= 10) & (w.wind < 15) & (w.precip_mm < 0.5) & ~snow, "wind15_20": (w.wind >= 15) & (w.wind < 20) & (w.precip_mm < 0.5) & ~snow,
         "wind20": (w.wind >= 20) & (w.precip_mm < 0.5) & ~snow, "wind15any": (w.wind >= 15) & ~snow, "snow": snow,
         "bad_any": ((w.precip_mm >= 2) | (w.wind >= 15)) & ~snow}
    return pd.DataFrame(L)


def load():
    S = pd.concat([pd.read_csv(RP / "sp" / f"w_{y}.csv", low_memory=False) for y in range(2009, 2026)])
    S = S[S.season_type.isin(["REG", "POST"])].copy()
    S["any_td"] = S.rushing_tds.fillna(0) + S.receiving_tds.fillna(0)
    S["fumbles"] = S.fumbles_lost_total.fillna(0) if "fumbles_lost_total" in S else 0
    S["ypc_num"] = S.rushing_yards
    S = S.sort_values(["player_id", "season", "week"])
    return S


STATS = {"QB": ["completions", "attempts", "passing_yards", "passing_tds", "passing_interceptions", "sacks_suffered", "carries", "rushing_yards"],
         "RB": ["carries", "rushing_yards", "rushing_tds", "receptions", "receiving_yards", "any_td", "fumbles"],
         "WR": ["receptions", "targets", "receiving_yards", "receiving_tds"], "TE": ["receptions", "targets", "receiving_yards", "receiving_tds"],
         "K": ["fg_made", "fg_att", "pat_made", "fg_missed"]}
ROLE = {"QB": ("attempts", 20), "RB": ("carries", 10), "WR": ("targets", 5), "TE": ("targets", 4), "K": ("pat_att", 0.5)}


def prep(S, G):
    out = []
    for pos, cols in STATS.items():
        d = S[S.position == pos].copy()
        for c in set(cols + [ROLE[pos][0], "passing_epa"]):
            if c not in d:
                continue
            d[c] = pd.to_numeric(d[c], errors="coerce").fillna(0)
            g = d.groupby(["player_id", "season"])[c]
            d["e_" + c] = g.transform(lambda s: s.shift().expanding().mean())
        d["n_prior"] = d.groupby(["player_id", "season"]).cumcount()
        d = d[(d.n_prior >= 3) & (d["e_" + ROLE[pos][0]] >= ROLE[pos][1])]
        d["pos"] = pos
        out.append(d)
    D = pd.concat(out)
    # implied team points
    G = G.copy()
    G["imp_home"] = (G.total_line + G.spread_line) / 2; G["imp_away"] = (G.total_line - G.spread_line) / 2
    imp = pd.concat([G[["game_id", "season", "week", "home", "imp_home"]].rename(columns={"home": "team", "imp_home": "imp"}),
                     G[["game_id", "season", "week", "away", "imp_away"]].rename(columns={"away": "team", "imp_away": "imp"})])
    return D, imp


def team_imp_all():
    g = pd.read_csv(RP / "games.csv"); g = g[g.season >= 2009]
    g["ih"] = (g.total_line + g.spread_line) / 2; g["ia"] = (g.total_line - g.spread_line) / 2
    t = pd.concat([g[["game_id", "season", "week", "home_team", "ih"]].set_axis(["game_id", "season", "week", "team", "imp"], axis=1),
                   g[["game_id", "season", "week", "away_team", "ia"]].set_axis(["game_id", "season", "week", "team", "imp"], axis=1)]).sort_values(["team", "season", "week"])
    t["imp_avg"] = t.groupby(["team", "season"]).imp.transform(lambda s: s.shift().expanding().mean())
    t["imp_ratio"] = (t.imp / t.imp_avg).clip(0.6, 1.5)
    return t[["game_id", "team", "imp", "imp_ratio"]]


def effect(df, stat, grp, adj=False, B=400):
    """df has columns game_id, grp flags, stat, e_stat; returns dict"""
    e = df["e_" + stat] * (df.imp_ratio if adj else 1)
    x = df.assign(a=df[stat], e=e, u=(df[stat] < df["e_" + stat]).astype(float))
    x = x[x.e.notna()]
    def agg(m):
        z = x[m]
        gs = z.groupby("game_id")[["a", "e"]].sum()
        return gs
    gn, gw = agg(x["normal"]), agg(x[grp])
    if len(gw) < 5 or gn.e.sum() == 0 or gw.e.sum() == 0:
        return None
    rn, rw = gn.a.sum() / gn.e.sum(), gw.a.sum() / gw.e.sum()
    bs = []
    an, en, aw, ew = gn.a.values, gn.e.values, gw.a.values, gw.e.values
    for _ in range(B):
        i = rng.integers(0, len(an), len(an)); j = rng.integers(0, len(aw), len(aw))
        bs.append((aw[j].sum() / ew[j].sum()) / (an[i].sum() / en[i].sum()) - 1)
    lo, hi = np.percentile(bs, [2.5, 97.5])
    un, uw = x[x["normal"]].u.mean(), x[x[grp]].u.mean()
    return {"eff": round(100 * (rw / rn - 1), 1), "lo": round(100 * lo, 1), "hi": round(100 * hi, 1), "games": len(gw), "rows": int(x[grp].sum()),
            "under_w": round(100 * uw, 1), "under_n": round(100 * un, 1)}


def main():
    W = pd.read_csv(HERE / "wx_games.csv")
    L = labels(W); W = pd.concat([W, L], axis=1)
    S = load()
    D, _ = prep(S, W)
    T = team_imp_all()
    D = D.merge(W[["game_id"] + list(L.columns)], on="game_id").merge(T, on=["game_id", "team"], how="left")
    D["imp_ratio"] = D.imp_ratio.fillna(1.0)
    D["era"] = pd.cut(D.season, [2008, 2015, 2020, 2025], labels=["09-15", "16-20", "21-25"])
    print({k: int(W[k].sum()) for k in L.columns})
    res = {}
    grps = [c for c in L.columns if c != "normal"]
    for pos, cols in STATS.items():
        d = D[D.pos == pos]
        for st in cols:
            for g in grps:
                r = effect(d, st, g)
                if not r:
                    continue
                ra = effect(d, st, g, adj=True, B=200)
                r["eff_lineadj"] = ra["eff"] if ra else None
                r["eff_lineadj_ci"] = [ra["lo"], ra["hi"]] if ra else None
                if g in ("rain", "wind15any", "snow", "bad_any", "rain_wind10"):
                    r["era"] = {str(e): (effect(d[d.era == e], st, g, B=100) or {}).get("eff") for e in ["09-15", "16-20", "21-25"]}
                res[f"{pos}|{st}|{g}"] = r
    # QB quality split for pass TDs / yds in rain or wind15
    d = D[D.pos == "QB"].copy()
    d["epa_pp"] = d.e_passing_epa / d.e_attempts
    d["tier"] = pd.qcut(d.epa_pp, 3, labels=["weak", "mid", "good"])
    for tier in ["weak", "mid", "good"]:
        for st in ["passing_tds", "passing_yards", "passing_interceptions", "completions"]:
            for g in ["rain", "bad_any", "wind15any"]:
                r = effect(d[d.tier == tier], st, g)
                if r:
                    res[f"QB_{tier}|{st}|{g}"] = r
    # pass TD count distribution: share of QB-games with 0 / <=1 pass TD
    for g in ["normal", "rain", "heavy_rain", "bad_any", "wind15any", "snow"]:
        z = d[d[g]]
        for tier in ["all", "weak", "good"]:
            zz = z if tier == "all" else z[z.tier == tier]
            res[f"QB_tdcount|{tier}|{g}"] = {"n": len(zz), "p0": round(100 * (zz.passing_tds == 0).mean(), 1), "ple1": round(100 * (zz.passing_tds <= 1).mean(), 1),
                                             "exp_td": round(zz.e_passing_tds.mean(), 2), "act_td": round(zz.passing_tds.mean(), 2)}
    # RB yards per carry
    d = D[D.pos == "RB"]
    for g in ["normal"] + grps:
        z = d[d[g]]
        res[f"RB_ypc|{g}"] = {"ypc": round(z.rushing_yards.sum() / z.carries.sum(), 2), "exp_ypc": round(z.e_rushing_yards.sum() / z.e_carries.sum(), 2), "n": len(z)}
    json.dump(res, open(HERE / ("hist_effects%s.json" % ("_schedwind" if os.environ.get("WINDSRC") == "sched" else "")), "w"), indent=0)
    D[["season", "week", "game_id", "player_id", "player_display_name", "team", "pos"]].to_csv(HERE / "_rows.csv.gz", index=False) if False else None
    for k, v in res.items():
        print(k, v)


if __name__ == "__main__":
    main()
