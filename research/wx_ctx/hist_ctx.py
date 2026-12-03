"""Context interactions for bad-weather game totals, 2009-2025 (+2026 wks so far), vs the CLOSING sportsbook total (nflverse games.csv).
Weather = MEASURED (ERA5, research/rain_props/wx_games.csv, kickoff hour + 3h). Hindsight: includes surprise rain the line never knew about,
so absolute under rates are inflated; use the splits (context A vs context B within bad weather) not the levels.
bad  = outdoor, not snow, (precip >= 1 mm over 4h) or (ERA5 wind >= 10 mph)     snow = snowfall >= 0.5cm or (temp<=33 and precip>=1)
Under win% vs closing total (pushes dropped). Break-even at -110 = 52.4%.  Bootstrap CI over games.
  python -I research/wx_ctx/hist_ctx.py   -> research/wx_ctx/hist_ctx.json
"""
import json, pathlib, numpy as np, pandas as pd
HERE = pathlib.Path("/home/claude/oxtail-lab/research/wx_ctx")
RP = pathlib.Path("/home/claude/rpdata")
rng = np.random.default_rng(3)
W = pd.read_csv(HERE.parent / "rain_props" / "wx_games.csv")
G = pd.read_csv(RP / "games.csv")
D = W.merge(G[["game_id", "roof", "surface", "stadium_id", "gametime", "weekday", "away_rest", "home_rest", "div_game", "game_type", "away_score", "home_score"]], on="game_id")
D = D[D.total.notna() & D.total_line.notna()].copy()

# hourly rain timing from the per-stadium ERA5 archive files
hr = {}
for sid in D.stadium_id.unique():
    p = RP / f"om_{sid}.json"
    if p.exists():
        h = json.loads(p.read_text())
        hr[sid] = pd.DataFrame({"pr": h["precipitation"], "wd": h["wind_speed_10m"], "gu": h["wind_gusts_10m"]}, index=pd.to_datetime(h["time"]))
def timing(r):
    t = pd.Timestamp(r.kick_utc).tz_localize(None).floor("h")
    h = hr.get(r.stadium_id)
    if h is None: return pd.Series({"pr_h1": np.nan, "pr_h2": np.nan, "pr_pre": np.nan})
    a = h.pr.reindex(pd.date_range(t, periods=4, freq="h")).fillna(0).values
    pre = h.pr.reindex(pd.date_range(t - pd.Timedelta(hours=6), periods=6, freq="h")).fillna(0).sum()
    return pd.Series({"pr_h1": a[:2].sum(), "pr_h2": a[2:].sum(), "pr_pre": pre})
D = pd.concat([D, D.apply(timing, axis=1)], axis=1)

snow = (D.snow_cm >= 0.5) | ((D.temp <= 33) & (D.precip_mm >= 1))
D["snow"] = snow
D["rain"] = (D.precip_mm >= 1) & ~snow
D["wind"] = D.wind >= 10
D["bad"] = (D.rain | D.wind) & ~snow
D["normal"] = (D.precip_mm < 0.3) & (D.wind < 10) & ~snow
D["under"] = D.total < D.total_line
D["push"] = D.total == D.total_line
D["miss"] = D.total - D.total_line

# context columns
home_roof = G[G.season >= 2009].groupby(["season", "home_team"]).roof.agg(lambda s: s.value_counts().index[0])
def is_dome(season, team):
    r = home_roof.get((season, team))
    return r in ("dome", "closed", "open")
WARM = {"MIA", "TB", "JAX", "LAC", "SD", "LA", "STL_x", "SF", "OAK", "CAR", "ARI", "HOU", "ATL", "NO", "DAL", "LV", "TEN"}
COLD = {"GB", "CHI", "BUF", "NE", "CLE", "PIT", "DEN", "KC", "NYG", "NYJ", "CIN", "BAL", "PHI", "WAS", "SEA"}
D["away_dome"] = [is_dome(s, a) for s, a in zip(D.season, D.away)]
D["home_cold"] = D.home.isin(COLD)
D["away_soft"] = [is_dome(s, a) or a in {"MIA", "TB", "JAX", "LAC", "SD", "LA", "SF", "OAK", "CAR"} for s, a in zip(D.season, D.away)]
D["grass"] = D.surface.fillna("").str.contains("grass")
D["windy_park"] = D.home.isin({"CLE", "BUF", "CHI", "NE", "PIT", "NYG", "NYJ"})
D["prime"] = (D.weekday != "Sunday") | (D.gametime.fillna("13:00") >= "19:00")
D["after_bye"] = (D.home_rest >= 13) | (D.away_rest >= 13)
D["early"] = D.week <= 8
D["tot_lo"] = D.total_line <= 40.5; D["tot_mid"] = (D.total_line > 40.5) & (D.total_line < 46); D["tot_hi"] = D.total_line >= 46
D["big_spread"] = D.spread_line.abs() >= 7
D["cold"] = D.temp < 40
D["gusty"] = D.gust >= 30
D["intense"] = D.precip_max >= 2      # a 2mm+ hour
D["rain_early"] = D.rain & (D.pr_h1 > D.pr_h2)
D["rain_late"] = D.rain & (D.pr_h2 > D.pr_h1)
D["rain_pre_dry_game"] = (D.pr_pre >= 2) & (D.precip_mm < 0.3) & ~snow   # rained before kick, dry during
D["wind15"] = D.wind & (W.set_index("game_id").loc[D.game_id, "wind"].values >= 15)
D["sched_wind15"] = D.sched_wind >= 15

def stat(z):
    z = z[~z.push]
    if len(z) < 8: return {"n": int(len(z))}
    u = z.under.values.astype(float); m = z.miss.values
    bs = [u[i].mean() for i in (rng.integers(0, len(u), len(u)) for _ in range(800))]
    roi = (u.mean() * 1.909 - 1) * 100
    return {"n": int(len(z)), "under": round(100 * u.mean(), 1), "ci": [round(100 * np.percentile(bs, 2.5), 1), round(100 * np.percentile(bs, 97.5), 1)],
            "roi_110": round(roi, 1), "miss": round(float(m.mean()), 2),
            "early_half": round(100 * z[z.season <= 2017].under.mean(), 1), "late_half": round(100 * z[z.season >= 2018].under.mean(), 1)}

R = {}
H = D[D.season <= 2026]
R["ALL_normal"] = stat(H[H.normal]); R["ALL_bad"] = stat(H[H.bad]); R["ALL_snow"] = stat(H[H.snow]); R["ALL_rain"] = stat(H[H.rain]); R["ALL_windonly"] = stat(H[H.wind & ~H.rain & ~H.snow])
CTX = ["away_dome", "away_soft", "home_cold", "grass", "windy_park", "prime", "after_bye", "early", "tot_lo", "tot_mid", "tot_hi", "big_spread", "cold",
       "gusty", "intense", "div_game"]
for c in CTX:
    B = H[H.bad]; B[c] = B[c].astype(bool)
    R[f"bad|{c}=1"] = stat(B[B[c]]); R[f"bad|{c}=0"] = stat(B[~B[c]])
    N = H[H.normal]; N[c] = N[c].astype(bool)
    R[f"normal|{c}=1"] = stat(N[N[c]]); R[f"normal|{c}=0"] = stat(N[~N[c]])
R["bad|both_soft_teams"] = stat(H[H.bad & H.away_soft & H.home.isin({"MIA", "TB", "JAX", "SF", "CAR", "LAC", "SD", "OAK", "LA"})])
R["rain|early_heavier"] = stat(H[H.rain_early]); R["rain|late_heavier"] = stat(H[H.rain_late])
R["rain|cold<45"] = stat(H[H.rain & (H.temp < 45)]); R["rain|warm>=60"] = stat(H[H.rain & (H.temp >= 60)])
R["rain|grass"] = stat(H[H.rain & H.grass]); R["rain|turf"] = stat(H[H.rain & ~H.grass])
R["wind|windy_park"] = stat(H[H.wind & ~H.rain & ~H.snow & H.windy_park]); R["wind|other_park"] = stat(H[H.wind & ~H.rain & ~H.snow & ~H.windy_park])
R["wind15|windy_park"] = stat(H[H.wind15 & ~H.snow & H.windy_park]); R["wind15|other"] = stat(H[H.wind15 & ~H.snow & ~H.windy_park])
R["wind|gust30+"] = stat(H[H.wind & ~H.snow & (H.gust >= 30)]); R["wind|gust<30"] = stat(H[H.wind & ~H.snow & (H.gust < 30)])
R["dry|gust30+_sust<10"] = stat(H[~H.wind & (H.gust >= 30) & (H.precip_mm < 0.3) & ~H.snow])
R["rain|intense_hour"] = stat(H[H.rain & H.intense]); R["rain|steady_no2mm_hour"] = stat(H[H.rain & ~H.intense])
R["prerain_dry_game"] = stat(H[H.rain_pre_dry_game])
R["sched_wind15_stadium"] = stat(H[H.sched_wind15 & ~H.snow])
R["bad|tot_hi&away_soft"] = stat(H[H.bad & H.tot_hi & H.away_soft])
R["bad|tot_lo&windy_park"] = stat(H[H.bad & H.tot_lo & H.windy_park])
R["bad|playoffs"] = stat(H[H.bad & (H.game_type != "REG")])
for k, v in R.items(): print(f"{k:32s} {v}")
json.dump(R, open(HERE / "hist_ctx.json", "w"), indent=0)
D.to_csv(HERE / "hist_ctx_games.csv.gz", index=False)
