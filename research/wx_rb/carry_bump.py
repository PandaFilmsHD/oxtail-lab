"""Rain bump for the carries model (scripts/fit_carries.py has wind but not rain).
RB carries ~ offset(log season-to-date carries) + spread + total + home + wind/10 (continuous, like fit_carries) + rain/light/snow dummies.
Measured weather (wx_games.csv, ERA5).  python -I research/wx_rb/carry_bump.py
"""
import pathlib, warnings
import numpy as np, pandas as pd, statsmodels.api as sm
warnings.filterwarnings("ignore")
R = pd.read_parquet("/home/claude/wxrb_raw/rb_frame.parquet")
R = R[(R.e_car >= 3) & R.cat.isin(["normal", "light", "rain", "heavy", "wind10_15", "wind15", "cold", "snow"])].copy()
R["rain"] = R.cat.isin(["rain", "heavy"]).astype(float); R["lightr"] = (R.cat == "light").astype(float); R["snow"] = (R.cat == "snow").astype(float)
R["heavy"] = (R.cat == "heavy").astype(float)
R["w10"] = R.wind / 10


def go(d, cols, lab):
    X = sm.add_constant(pd.DataFrame({"spread": d.spread.fillna(0) / 7, "total": (d.total_line.fillna(44) - 44) / 7, "home": d.home, "w10": d.w10, **{c: d[c] for c in cols}}))
    m = sm.GLM(d.car, X, family=sm.families.Poisson(), offset=np.log(d.e_car)).fit(cov_type="cluster", cov_kwds={"groups": pd.factorize(d.game_id)[0]})
    print(lab.ljust(26), "n=%d" % len(d), " ".join(f"{c}={100*(np.exp(m.params[c])-1):+.1f}% [{100*(np.exp(m.params[c]-1.96*m.bse[c])-1):+.1f},{100*(np.exp(m.params[c]+1.96*m.bse[c])-1):+.1f}]" for c in cols + ["w10"]))


go(R[R.e_car >= 8], ["rain", "lightr", "snow"], "RB e_car>=8")
go(R[R.e_car >= 8], ["rain", "heavy", "lightr", "snow"], "RB e_car>=8 heavy extra")
go(R, ["rain", "lightr", "snow"], "RB all e_car>=3")
for nm, m in {"bellcow": R.role == "bellcow", "lead": R.role == "lead", "rb2": R.role == "rb2", "rb3": R.role == "rb3"}.items():
    go(R[m], ["rain", "lightr", "snow"], nm)
for e in ["09-15", "16-20", "21-25"]:
    go(R[(R.era == e) & (R.e_car >= 8)], ["rain", "lightr", "snow"], "e_car>=8 era " + e)
