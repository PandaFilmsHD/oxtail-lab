"""History follow-ups (game level): total ladder rungs, low vs high totals, rain timing, gusts, division games, dome visitors,
spread/ML by fav quality, TD composition, 2pt rate.  Needs gm_lab.parquet / tg_lab.parquet from ana.py.  python -I ana2.py -> ana2.json
"""
import json, pathlib, datetime as dt
import numpy as np, pandas as pd
HERE = pathlib.Path("/home/claude/oxtail-lab/research/wx_score")
OUT = {}
rng = np.random.default_rng(5)


def wilson(k, n):
    if n == 0:
        return [None, None]
    p = k / n; z = 1.96; d = 1 + z * z / n; c = p + z * z / (2 * n); s = z * np.sqrt(p * (1 - p) / n + z * z / (4 * n * n))
    return [round(100 * (c - s) / d, 1), round(100 * (c + s) / d, 1)]


def main():
    G = pd.read_parquet(HERE / "gm_lab.parquet"); T = pd.read_parquet(HERE / "tg_lab.parquet")
    G["tot"] = G.pts + G.pa; G["dev"] = G.tot - G.total_line
    G = G[G.season <= 2026]
    # 1) ladder: under rate at total_line + k, wx vs normal; ROI if priced at the normal-game rate (fair market) -> wx/normal - 1
    lad = {}
    for g in ["normal", "rain", "rain_wind10", "heavy_rain", "bad", "wind15any", "snow", "cold"]:
        z = G[G[g]]
        row = {"n": len(z)}
        for k in [-7, -3, 0, 3, 6, 10, 14]:
            u = (z.dev < k).mean(); un = (G[G.normal].dev < k).mean()
            row[f"+{k}"] = {"under%": round(100 * u, 1), "norm%": round(100 * un, 1), "roi_vs_fair": round(100 * (u / un - 1), 1),
                            "ci": wilson(int((z.dev < k).sum()), len(z))}
        lad[g] = row
    OUT["ladder"] = lad
    # 2) totals ratio by total_line band
    band = {}
    for g in ["rain", "rain_wind10", "bad", "wind15any", "snow", "cold"]:
        for lab, m in (("tot<=40", G.total_line <= 40), ("40.5-45", (G.total_line > 40) & (G.total_line <= 45)), ("tot>45", G.total_line > 45)):
            z = G[G[g] & m]; zn = G[G.normal & m]
            if len(z) < 10:
                continue
            band[f"{g}|{lab}"] = {"n": len(z), "pts/line": round(z.tot.sum() / z.total_line.sum(), 3), "norm_pts/line": round(zn.tot.sum() / zn.total_line.sum(), 3),
                                  "under%": round(100 * (z.dev < 0).mean(), 1), "ci": wilson(int((z.dev < 0).sum()), len(z)), "norm_under%": round(100 * (zn.dev < 0).mean(), 1)}
    OUT["by_total"] = band
    # 3) rain timing + gusts from ERA5 hourly
    W = pd.read_csv("/home/claude/oxtail-lab/research/rain_props/wx_games.csv")
    sched = pd.read_csv("/home/claude/rpdata/games.csv").set_index("game_id")
    om = {}
    rows = []
    for _, r in W.iterrows():
        sid = sched.loc[r.game_id, "stadium_id"]
        if sid not in om:
            om[sid] = json.loads(pathlib.Path(f"/home/claude/rpdata/om_{sid}.json").read_text())
            om[sid]["idx"] = {t: i for i, t in enumerate(om[sid]["time"])}
        h = om[sid]; k = dt.datetime.fromisoformat(r.kick_utc); i = h["idx"].get(k.strftime("%Y-%m-%dT%H:00"))
        if i is None:
            continue
        p = [x or 0 for x in h["precipitation"][i - 6:i + 5]]
        wd = [x or 0 for x in h["wind_speed_10m"][i:i + 4]]
        rows.append({"game_id": r.game_id, "pre6": sum(p[0:6]), "early": sum(p[6:8]), "late": sum(p[8:11]), "wind_k": wd[0], "wind_late": np.mean(wd[2:4])})
    R = pd.DataFrame(rows)
    G = G.merge(R, on="game_id", how="left")
    nos = ~G.snow
    tim = {}
    defs = {"early_only(>=1.5mm h0-1,<0.5 h2-4)": (G.early >= 1.5) & (G.late < 0.5) & nos, "late_only(<0.5 h0-1,>=1.5 h2-4)": (G.early < 0.5) & (G.late >= 1.5) & nos,
            "both": (G.early >= 1) & (G.late >= 1) & nos, "pre_only(>=3mm 6h before, <0.3 in game)": (G.pre6 >= 3) & (G.early + G.late < 0.3) & nos,
            "wind_rises(late-kick>=5,late>=12)": (G.wind_late - G.wind_k >= 5) & (G.wind_late >= 12) & (G.precip_mm < 0.5) & nos,
            "wind_falls(kick-late>=5,kick>=12)": (G.wind_k - G.wind_late >= 5) & (G.wind_k >= 12) & (G.precip_mm < 0.5) & nos}
    T2 = T.merge(R, on="game_id", how="left")
    for lab, m in defs.items():
        z = G[m]
        if len(z) < 8:
            continue
        hz = T2[T2.game_id.isin(z.game_id)]
        hn = T[T.normal]
        tim[lab] = {"n": len(z), "pts/line": round(z.tot.sum() / z.total_line.sum(), 3), "under%": round(100 * (z.dev < 0).mean(), 1), "ci": wilson(int((z.dev < 0).sum()), len(z)),
                    "h1/exp": round(hz.h1.sum() / hz.e_h1.sum() / (hn.h1.sum() / hn.e_h1.sum()), 3), "h2/exp": round(hz.h2.sum() / hz.e_h2.sum() / (hn.h2.sum() / hn.e_h2.sum()), 3)}
    # gust split in dry games
    for lab, m in (("gust30+ dry wind<15", (G.precip_mm < 0.5) & (G.wind < 15) & nos & (G.game_id.isin(W[W.gust >= 30].game_id))),
                   ("gust<25 dry wind10-15", (G.precip_mm < 0.5) & (G.wind >= 10) & (G.wind < 15) & nos & G.game_id.isin(W[W.gust < 25].game_id))):
        z = G[m]
        tim[lab] = {"n": len(z), "pts/line": round(z.tot.sum() / z.total_line.sum(), 3), "under%": round(100 * (z.dev < 0).mean(), 1), "ci": wilson(int((z.dev < 0).sum()), len(z))}
    OUT["timing"] = tim
    # 4) division games and dome visitors (game total)
    dv = {}
    dome_home = set(T[(T.home == 1) & T.roof.isin(["dome", "closed"])].groupby("team").size().loc[lambda s: s > 20].index)
    G["dome_vis"] = G.opp.isin(dome_home)       # G rows are home-team rows; opp = visitor
    for g in ["normal", "rain", "bad", "rain_or_wind10", "cold", "snow"]:
        for lab, m in (("div", G.div_game == 1), ("nondiv", G.div_game == 0), ("dome_visitor", G.dome_vis), ("outdoor_visitor", ~G.dome_vis)):
            z = G[G[g] & m]
            if len(z) < 10:
                continue
            dv[f"{g}|{lab}"] = {"n": len(z), "pts/line": round(z.tot.sum() / z.total_line.sum(), 3), "under%": round(100 * (z.dev < 0).mean(), 1), "ci": wilson(int((z.dev < 0).sum()), len(z)),
                                "home_cover%": round(100 * (z.margin > z.spread_line)[z.margin != z.spread_line].mean(), 1)}
    OUT["div_dome"] = dv
    # 5) spread: favorite cover by home/away fav, and margin vs spread mean with CI
    sp = {}
    G["fav_home"] = G.spread_line > 0
    G["fav_margin_vs"] = np.where(G.fav_home, G.margin - G.spread_line, -G.margin - (-G.spread_line))   # fav margin minus expected
    for g in ["normal", "rain", "heavy_rain", "rain_wind10", "bad", "wind15any", "snow", "cold", "frigid"]:
        for lab, m in (("all", G.spread_line != 0), ("home_fav", G.fav_home), ("road_fav", ~G.fav_home & (G.spread_line != 0)), ("fav>=7", G.spread_line.abs() >= 7), ("fav3.5-6.5", G.spread_line.abs().between(3.5, 6.5)), ("fav<=3", G.spread_line.abs() <= 3)):
            z = G[G[g] & m]
            if len(z) < 12:
                continue
            x = z.fav_margin_vs.values
            bs = [x[rng.integers(0, len(x), len(x))].mean() for _ in range(500)]
            zc = z[z.fav_margin_vs != 0]
            k = int((zc.fav_margin_vs > 0).sum())
            sp[f"{g}|{lab}"] = {"n": len(z), "fav_cover%": round(100 * k / len(zc), 1), "ci": wilson(k, len(zc)), "fav_margin_vs_line": round(x.mean(), 2),
                                "ci_margin": [round(np.percentile(bs, 2.5), 2), round(np.percentile(bs, 97.5), 2)],
                                "fav_ml_win%": round(100 * (np.where(z.fav_home, z.margin > 0, z.margin < 0)).mean(), 1),
                                "era": {e: round(z[z.era == e].fav_margin_vs.mean(), 2) for e in ["09-15", "16-20", "21-26"]}}
    OUT["spread"] = sp
    # 6) TD composition and 2pt per TD (team level)
    P = []
    for y in range(2009, 2027):
        f = pathlib.Path("/home/claude/wxs_raw" if y < 2018 else "/home/claude/sa_raw") / f"pbp_{y}.parquet"
        p = pd.read_parquet(f, columns=["game_id", "pass_touchdown", "rush_touchdown", "return_touchdown", "two_point_attempt", "touchdown"])
        P.append(p.groupby("game_id")[["pass_touchdown", "rush_touchdown", "return_touchdown", "two_point_attempt", "touchdown"]].sum())
    P = pd.concat(P).reset_index()
    GG = G.merge(P, on="game_id")
    tc = {}
    for g in ["normal", "rain", "heavy_rain", "rain_wind10", "bad", "wind15any", "snow", "cold"]:
        z = GG[GG[g]]
        tc[g] = {"n": len(z), "pass_td_pg": round(z.pass_touchdown.mean(), 2), "rush_td_pg": round(z.rush_touchdown.mean(), 2), "ret_td_pg": round(z.return_touchdown.mean(), 3),
                 "rush_share%": round(100 * z.rush_touchdown.sum() / (z.rush_touchdown.sum() + z.pass_touchdown.sum()), 1),
                 "2pt_per_td%": round(100 * z.two_point_attempt.sum() / z.touchdown.sum(), 1), "total_line": round(z.total_line.mean(), 1)}
    OUT["td_mix"] = tc
    json.dump(OUT, open(HERE / "ana2.json", "w"), indent=1, default=float)
    for k, v in OUT.items():
        print("\n==", k)
        for a, b in v.items():
            print(a, b)


if __name__ == "__main__":
    main()
