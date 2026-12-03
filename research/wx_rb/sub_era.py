"""Era / robustness checks for the subgroup survivors from hist.py (uses frames cached by hist.py).
  python -I research/wx_rb/sub_era.py -> sub_era.json
"""
import json, pathlib, sys
import numpy as np, pandas as pd
sys.path.insert(0, str(pathlib.Path(__file__).parent))
from hist import fit
HERE = pathlib.Path(__file__).parent; RAW = pathlib.Path("/home/claude/wxrb_raw")
T = pd.read_parquet(RAW / "team_frame.parquet"); R = pd.read_parquet(RAW / "rb_frame.parquet")
T = T[T.nprior >= 3].copy()
T["rbypc_off"] = T.rb_runs * (T.e_rb_rush_yds / T.e_rb_runs)
R["off_ypc"] = R.car * (R.e_ryds / R.e_car)
out = {}
ERAS = ["09-15", "16-20", "21-25"]


def both(name, d, y, off, keys=("rain_any", "light", "wind15", "snow")):
    r = fit(d, y, off, pooled=True)
    out[name] = {"all": {k: r.get(k) for k in keys}, "era": {e: (fit(d[d.era == e], y, off, pooled=True).get("rain_any")) for e in ERAS},
                 "precip_any": fit(d.assign(cat=d.cat.replace({"light": "rain"})), y, off, pooled=True).get("rain_any")}


print("dome teams", T.dome_team.mean(), T[T.dome_team.astype(bool) & (T.home == 0)].cat.value_counts().to_dict())
subsT = {"fav7": T.spread >= 7, "fav3plus": T.spread >= 3, "dog3plus": T.spread <= -3, "grass": T.grass == 1, "turf": T.grass == 0,
         "dome_away": T.dome_team.astype(bool) & (T.home == 0), "outdoor_team": ~T.dome_team.astype(bool), "all": T.spread > -99}
for nm, m in subsT.items():
    for y, off in [("rb_rush_yds", "e_rb_rush_yds"), ("rb_runs", "e_rb_runs"), ("rb_rush_yds", "rbypc_off"), ("h1_rb_runs", "e_h1_rb_runs"), ("h2_rb_runs", "e_h2_rb_runs"),
                   ("rb_rec", "e_rb_rec"), ("rb_recyds", "e_rb_recyds"), ("rb_rush_td", "e_rb_rush_td"), ("fumbles_lost", "e_fumbles_lost"), ("plays", "e_plays")]:
        both(f"T|{nm}|{y}|{off}", T[m], y, off)
B = R[R.e_car >= 8]
subsR = {"all8": B.spread > -99, "bellcow": B.role == "bellcow", "lead": B.role == "lead", "power": B.wt == "power", "mid": B.wt == "mid", "lightwt": B.wt == "light",
         "fav7": B.spread >= 7, "fav3plus": B.spread >= 3, "dog3plus": B.spread <= -3, "turf": B.grass == 0, "grass": B.grass == 1,
         "highrec": B.e_tgt >= 4, "bc_fav3": (B.role == "bellcow") & (B.spread >= 3)}
for nm, m in subsR.items():
    for y, off in [("car", "e_car"), ("ryds", "e_ryds"), ("ryds", "off_ypc"), ("rec", "e_rec"), ("recyds", "e_recyds"), ("tgt", "e_tgt"), ("rtd", "e_rtd"), ("long", "e_long")]:
        both(f"R|{nm}|{y}|{off}", B[m], y, off)
# all RBs incl backups (car>=3 expectation) for team-level concentration
A = R[R.e_car >= 3]
for nm, m in {"rb3": A.role == "rb3", "rb2": A.role == "rb2"}.items():
    for y, off in [("car", "e_car"), ("ryds", "e_ryds")]:
        both(f"R|{nm}|{y}|{off}", A[m], y, off)
json.dump(out, open(HERE / "sub_era.json", "w"), indent=0)
for k, v in out.items():
    print(k.ljust(42), "rain", v["all"]["rain_any"], "| prec>=0.5", v["precip_any"], "| light", v["all"]["light"], "| era", [x[0] if x else None for x in v["era"].values()])
