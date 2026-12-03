"""Alt-ladder check: share of player-games beating k x line-adjusted expectation (rain vs normal), by role.  python -I tails.py"""
import pathlib, numpy as np, pandas as pd
R = pd.read_parquet(pathlib.Path(__file__).parent / "_rows.parquet")
R = R[R.season <= 2025]
roles = {"WR1": (R.position == "WR") & (R.rk == 1) & (R.e_tgt >= 5), "WR2": (R.position == "WR") & (R.rk == 2) & (R.e_tgt >= 4),
         "WR3": (R.position == "WR") & (R.rk == 3) & (R.e_tgt >= 2.5), "TE1": (R.position == "TE") & (R.rk == 1) & (R.e_tgt >= 4)}
for st in ["yds", "rec"]:
    for nm, m in roles.items():
        x = R[m]; e = x["e_" + st] * x.imp_ratio
        line = []
        for k in [0.5, 0.75, 1.0, 1.25, 1.5, 2.0]:
            o = x[st] > k * e
            pn, pr = o[x.normal].mean(), o[x.rain].mean(); n = x.rain.sum()
            se = np.sqrt(pr * (1 - pr) / n)
            line.append(f"k{k}: {100*pn:4.1f}->{100*pr:4.1f}(rel {100*(pr/pn-1):+4.0f}%)")
        print(st, nm, f"n_rain={x.rain.sum()}", " | ".join(line))
