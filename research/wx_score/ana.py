"""History 2009-2025 (+2026 to wk12): bad-weather scoring structure / kicking / sides vs closing lines.
Expectation for team-game stats = model fitted on NORMAL outdoor games only (OLS of stat on team implied total, opp implied, season),
so the effect is what the betting line does NOT already price.  Effect = sum(actual)/sum(expected) - 1, 95% CI = game bootstrap.
Weather = measured ERA5 labels from research/rain_props (same definitions).  python -I ana.py -> ana.json
"""
import json, pathlib, sys
import numpy as np, pandas as pd
sys.path.insert(0, "/home/claude/oxtail-lab/research/rain_props")
from hist_effects import labels
HERE = pathlib.Path("/home/claude/oxtail-lab/research/wx_score")
rng = np.random.default_rng(11)
OUT = {}


def wilson(k, n):
    if n == 0:
        return (None, None)
    p = k / n; z = 1.96; d = 1 + z * z / n; c = p + z * z / (2 * n); s = z * np.sqrt(p * (1 - p) / n + z * z / (4 * n * n))
    return round(100 * (c - s) / d, 1), round(100 * (c + s) / d, 1)


def load():
    T = pd.read_parquet(HERE / "tg.parquet"); G = pd.read_parquet(HERE / "gl.parquet")
    W = pd.read_csv("/home/claude/oxtail-lab/research/rain_props/wx_games.csv")
    L = labels(W); W = pd.concat([W, L], axis=1)
    W["cold"] = (W.temp <= 32) & ~L.snow & (W.precip_mm < 0.5)
    W["frigid"] = (W.temp <= 20) & ~L.snow
    W["bad"] = ((W.precip_mm >= 2) | (W.wind >= 15)) & ~L.snow          # measured version of the known rule
    W["rain_or_wind10"] = ((W.precip_mm >= 2) | (W.wind >= 10)) & ~L.snow
    # rain timing within the 4h window from hourly ERA5
    W["outdoor"] = True
    T = T.merge(G[["game_id", "spread_line", "total_line", "roof", "div_game", "home_moneyline", "away_moneyline", "weekday", "gametime"]], on="game_id")
    T = T[T.total_line.notna() & T.spread_line.notna()]
    sgn = np.where(T.home == 1, 1, -1)
    T["it"] = (T.total_line + sgn * T.spread_line) / 2; T["oit"] = (T.total_line - sgn * T.spread_line) / 2
    T["spr"] = sgn * T.spread_line          # expected margin for this team (+ = favorite)
    T = T.merge(W[["game_id", "precip_mm", "wind", "temp", "snow_cm", "outdoor"] + list(L.columns) + ["cold", "frigid", "bad", "rain_or_wind10"]], on="game_id", how="left")
    T["outdoor"] = T.outdoor.fillna(False).astype(bool)
    for c in list(L.columns) + ["cold", "frigid", "bad", "rain_or_wind10"]:
        T[c] = T[c].fillna(False).astype(bool) & T.outdoor
    T["era"] = pd.cut(T.season, [2008, 2015, 2020, 2026], labels=["09-15", "16-20", "21-26"]).astype(str)
    T["to"] = T.ints + T.fl
    T["fg_miss"] = T.fga - T.fgm; T["xp_miss"] = T.xpa - T.xpm
    T["fg_first"] = (T.first_score == "FG").astype(float)
    T["fg_long40"] = (T.fg_long >= 40).astype(float); T["fg_long45"] = (T.fg_long >= 45).astype(float); T["fg_long50"] = (T.fg_long >= 50).astype(float)
    return T, W


GROUPS = ["light_rain", "rain", "heavy_rain", "rain_calm", "rain_wind10", "wind10_15", "wind15_20", "wind20", "wind15any", "snow", "cold", "frigid", "bad"]


def expect(T, stat):
    """fit stat ~ it + oit + season on normal outdoor games; return predictions for all rows"""
    n = T[T.normal & T[stat].notna()]
    X = lambda d: np.c_[np.ones(len(d)), d.it, d.oit, d.season - 2017, d.it ** 2]
    b, *_ = np.linalg.lstsq(X(n), n[stat].values, rcond=None)
    return X(T) @ b


def eff(T, stat, grp, B=400, sub=None):
    d = T if sub is None else T[sub]
    w = d[d[grp] & d[stat].notna()]
    if w.game_id.nunique() < 8:
        return None
    gs = w.groupby("game_id")[[stat, "e_" + stat]].sum()
    a, e = gs[stat].values, gs["e_" + stat].values
    r = a.sum() / e.sum()
    bs = [a[i].sum() / e[i].sum() for i in (rng.integers(0, len(a), len(a)) for _ in range(B))]
    n = d[d.normal & d[stat].notna()].groupby("game_id")[[stat, "e_" + stat]].sum()
    rn = n[stat].sum() / n["e_" + stat].sum()
    return {"eff": round(100 * (r / rn - 1), 1), "ci": [round(100 * (np.percentile(bs, 2.5) / rn - 1), 1), round(100 * (np.percentile(bs, 97.5) / rn - 1), 1)],
            "games": int(len(gs)), "act": round(a.sum() / len(w), 3), "exp": round(e.sum() / len(w) * rn, 3)}


def main():
    T, W = load()
    T = T[T.season <= 2026]
    STATS = ["pts", "h1", "h2", "q1", "q2", "q3", "q4", "off_td", "fga", "fgm", "fg_miss", "fga40", "fgm40", "fga50", "fgm50", "fg_long", "fg_long40", "fg_long45", "fg_long50",
             "xpa", "xpm", "xp_miss", "tpa", "tpm", "k_pts", "punts", "to", "ints", "fl", "d_sack", "nonoff_td", "d_saf", "d_blk", "dst_pts", "dst_pa_pts", "fg_first"]
    for s in STATS:
        T["e_" + s] = expect(T, s)
    res = {}
    for s in STATS:
        for g in GROUPS:
            r = eff(T, s, g)
            if r:
                if g in ("rain", "rain_wind10", "wind15any", "snow", "bad", "cold"):
                    r["era"] = {e: (eff(T, s, g, B=100, sub=T.era == e) or {}).get("eff") for e in ["09-15", "16-20", "21-26"]}
                res[f"{s}|{g}"] = r
    OUT["eff"] = res
    # fav vs dog team totals in bad weather
    sp = {}
    for g in ["rain", "rain_wind10", "wind15any", "bad", "snow", "cold"]:
        for lab, m in (("fav", T.spr > 0), ("dog", T.spr < 0), ("bigfav7", T.spr >= 7), ("bigdog7", T.spr <= -7),
                       ("hi_it24", T.it >= 24), ("lo_it20", T.it < 20), ("home", T.home == 1), ("away", T.home == 0)):
            r = eff(T, "pts", g, sub=m)
            if r:
                sp[f"pts|{g}|{lab}"] = r
        # dome team (home stadium dome/closed) playing away outdoors in bad weather
    dome_home = set(T[(T.home == 1) & T.roof.isin(["dome", "closed"])].groupby("team").size().loc[lambda s: s > 20].index)
    T["dome_team"] = T.team.isin(dome_home)
    for g in ["rain", "bad", "wind15any", "cold", "snow", "rain_or_wind10"]:
        for lab, m in (("dome_team_away", T.dome_team & (T.home == 0)), ("outdoor_team_away", ~T.dome_team & (T.home == 0))):
            r = eff(T, "pts", g, sub=m)
            if r:
                sp[f"pts|{g}|{lab}"] = r
    OUT["team_split"] = sp
    # team-total under rate vs implied team total (proxy: actual < implied)
    tt = {}
    for g in ["normal", "rain", "rain_wind10", "wind15any", "bad", "snow", "cold"]:
        for lab, m in (("all", T.it > 0), ("fav", T.spr > 0), ("dog", T.spr < 0)):
            z = T[T[g] & m]
            k = int((z.pts < z.it).sum()); n = len(z)
            tt[f"{g}|{lab}"] = {"n": n, "under%": round(100 * k / n, 1), "ci": wilson(k, n)}
    OUT["team_total_under"] = tt
    # ATS / ML (one row per game: home perspective; dog = team with spr<0)
    Gm = T[T.home == 1].copy()
    Gm["margin"] = Gm.pts - Gm.pa
    Gm["fav_cover"] = np.where(Gm.spread_line > 0, Gm.margin > Gm.spread_line, -Gm.margin > -Gm.spread_line)
    Gm["push"] = Gm.margin == Gm.spread_line
    Gm["dog_win"] = np.where(Gm.spread_line > 0, Gm.margin < 0, Gm.margin > 0)
    Gm["tie"] = Gm.margin == 0

    def nv(ml):
        return np.where(ml < 0, -ml / (-ml + 100), 100 / (ml + 100))
    ph, pa_ = nv(Gm.home_moneyline), nv(Gm.away_moneyline)
    Gm["p_home"] = ph / (ph + pa_)
    Gm["p_dog"] = np.where(Gm.spread_line > 0, 1 - Gm.p_home, Gm.p_home)
    Gm["home_cover"] = Gm.margin > Gm.spread_line
    Gm["abs_marg_vs_spread"] = (Gm.margin - Gm.spread_line).abs()
    Gm["abs_margin"] = Gm.margin.abs(); Gm["abs_spread"] = Gm.spread_line.abs()
    ats = {}
    for g in ["normal", "light_rain", "rain", "heavy_rain", "rain_wind10", "wind15any", "wind20", "bad", "snow", "cold", "frigid"]:
        for lab, m in (("all", Gm.abs_spread > 0), ("spread>=7", Gm.abs_spread >= 7), ("spread<=3", Gm.abs_spread <= 3)):
            z = Gm[Gm[g] & m & ~Gm.push]
            if len(z) < 15:
                continue
            k = int((~z.fav_cover).sum()); n = len(z)
            zz = Gm[Gm[g] & m & Gm.p_dog.notna()]
            ats[f"{g}|{lab}"] = {"n": n, "dog_cover%": round(100 * k / n, 1), "ci": wilson(k, n),
                                 "home_cover%": round(100 * z.home_cover.mean(), 1),
                                 "dog_ml_win%": round(100 * zz.dog_win.mean(), 1), "dog_ml_implied%": round(100 * zz.p_dog.mean(), 1), "n_ml": len(zz),
                                 "abs_margin/abs_spread": round(z.abs_margin.mean() / max(z.abs_spread.mean(), .1), 3),
                                 "ot%": round(100 * z.ot.mean(), 1), "era_dog_cover": {e: round(100 * (~z[z.era == e].fav_cover).mean(), 1) for e in ["09-15", "16-20", "21-26"]}}
    OUT["ats"] = ats
    # OT and close-game rates per game
    # first score type per game
    fs = {}
    for g in ["normal", "rain", "rain_wind10", "wind15any", "bad", "snow", "cold"]:
        z = Gm[Gm[g]]
        k = int((z.first_score == "FG").sum()); n = int(z.first_score.notna().sum())
        fs[g] = {"n": n, "first_FG%": round(100 * k / n, 1), "ci": wilson(k, n), "first_TD%": round(100 * (z.first_score == "TD").mean(), 1),
                 "ot%": round(100 * z.ot.mean(), 1), "tie%": round(100 * z.tie.mean(), 2),
                 "total_line": round(z.total_line.mean(), 1)}
    OUT["first_score"] = fs
    # rain timing: precip in first 2h vs last 2h of the window (ERA5 hourly)
    T.to_parquet(HERE / "tg_lab.parquet"); Gm.to_parquet(HERE / "gm_lab.parquet")
    json.dump(OUT, open(HERE / "ana.json", "w"), indent=1)
    # print digest
    for k, v in res.items():
        if any(k.endswith("|" + g) for g in ["rain", "rain_wind10", "wind15any", "snow", "bad", "cold", "heavy_rain"]):
            sig = "*" if (v["ci"][0] > 0 or v["ci"][1] < 0) else " "
            print(f"{sig} {k:24s} {v['eff']:+6.1f} [{v['ci'][0]:+.1f},{v['ci'][1]:+.1f}] g={v['games']} act={v['act']} exp={v['exp']} {v.get('era','')}")
    for blk in ("team_split", "team_total_under", "ats", "first_score"):
        print("\n==", blk)
        for k, v in OUT[blk].items():
            print(k, v)


if __name__ == "__main__":
    main()
