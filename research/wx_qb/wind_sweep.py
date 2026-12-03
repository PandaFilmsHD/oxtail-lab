"""Wind threshold sweep 2009-2025 for QB pass yds / TDs / completions (dry, no snow), ERA5 wind and stadium (schedule) wind.
   python -I research/wx_qb/wind_sweep.py"""
import pathlib, sys
import numpy as np, pandas as pd
HERE = pathlib.Path(__file__).parent
sys.path.insert(0, str(HERE)); from hist import eff
T = pd.read_parquet(HERE / "rows.parquet")
W = pd.read_csv(HERE.parents[0] / "rain_props/wx_games.csv")[["game_id", "sched_wind"]]
T = T.merge(W, on="game_id", how="left")
H = T[(T.season <= 2025) & (T.n_prior >= 3) & (T.qbshare >= 0.8) & (T.e_att >= 20)].copy()
dry = (H.precip_mm < 0.5) & ~H.snow
for src in ["wind", "sched_wind"]:
    for lo, hi in [(10, 12), (12, 15), (15, 18), (18, 99), (15, 99), (12, 99), (20, 99)]:
        H["g"] = dry & (H[src] >= lo) & (H[src] < hi)
        s = f"{src:10s} {lo}-{hi}: "
        for st in ["pyds", "ptd", "cmp", "att"]:
            H["_a"] = H[st]; H["_e"] = H["e_" + st]
            r = eff(H, "_a", "_e", "g", 300)
            H["_e"] = H["e_" + st] * H.imp_ratio
            ra = eff(H, "_a", "_e", "g", 100)
            u = (H[H.g][st] < H[H.g]["e_" + st]).mean() - (H[H.normal][st] < H[H.normal]["e_" + st]).mean()
            s += f"{st} {r['eff']:+.1f}[{r['lo']:+.0f},{r['hi']:+.0f}] adj{ra['eff']:+.1f} under+{100*u:.0f}pp | "
        print(s, "n", r["n"])
