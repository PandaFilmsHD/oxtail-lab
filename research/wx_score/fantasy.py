"""D/ST and kicker DK fantasy points in bad weather, and the part fit_dk.py's features (implied totals, spread, schedule wind, cold<=32F) miss.
Regular season outdoor games 2012-2026 (fit_dk seasons). OLS: pts ~ it + opp_it + spread + home + sched_wind + cold + weather flags; bootstrap by game.
python -I fantasy.py -> fantasy.json
"""
import json, pathlib
import numpy as np, pandas as pd
HERE = pathlib.Path("/home/claude/oxtail-lab/research/wx_score")
rng = np.random.default_rng(9)
T = pd.read_parquet(HERE / "tg_lab.parquet"); G = pd.read_parquet(HERE / "gl.parquet")[["game_id", "wind", "temp"]].rename(columns={"wind": "swind", "temp": "stemp"})
T = T.merge(G, on="game_id")
T = T[(T.season >= 2012) & (T.post == 0) & T.outdoor].copy()
T["swind"] = T.swind.fillna(8.0); T["cold"] = (T.stemp <= 32).astype(float)
OUT = {}
flags = {"rain": "rain", "heavy_rain": "heavy_rain", "rain_wind10": "rain_wind10", "wind15any_era5": "wind15any", "snow": "snow"}
for y in ["dst_pts", "k_pts", "dst_pa_pts"]:
    for lab, f in flags.items():
        X = np.c_[np.ones(len(T)), T.it, T.oit, T.spr, T.home, T.swind, T.cold, T[f].astype(float)]
        yv = T[y].values; gid = T.game_id.values
        b, *_ = np.linalg.lstsq(X, yv, rcond=None)
        ug = np.unique(gid); idx = {g: np.where(gid == g)[0] for g in ug}
        bs = []
        for _ in range(300):
            s = np.concatenate([idx[g] for g in rng.choice(ug, len(ug))])
            bb, *_ = np.linalg.lstsq(X[s], yv[s], rcond=None); bs.append(bb[-1])
        base = T[T.normal][y].mean()
        raw = T[T[f]][y].mean()
        OUT[f"{y}|{lab}"] = {"n_team_games": int(T[f].sum()), "incremental_pts": round(b[-1], 2), "ci": [round(np.percentile(bs, 2.5), 2), round(np.percentile(bs, 97.5), 2)],
                             "pct_of_normal_avg": round(100 * b[-1] / base, 1), "raw_avg": round(raw, 2), "normal_avg": round(base, 2),
                             "coef_sched_wind_per_mph": round(b[5], 3), "coef_cold": round(b[6], 2)}
json.dump(OUT, open(HERE / "fantasy.json", "w"), indent=1)
for k, v in OUT.items():
    print(k, v)
