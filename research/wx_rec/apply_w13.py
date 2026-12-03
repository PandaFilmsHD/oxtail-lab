"""Week-13 2026 receiver board for the rain games: role (WR1/WR2/WR3/TE1 by 2026 season-to-date targets/game), current Kalshi rung nearest 60c NO,
history effect for that role (line-adjusted, rain or rain+wind10), and a conservative max price (half the history effect, minus fee, minus 2c).
WATCH-LIST ONLY (no receiver rule passed the 2025-26 market test).  python -I research/wx_rec/apply_w13.py
"""
import json, math, pathlib, sys
import numpy as np, pandas as pd
HERE = pathlib.Path(__file__).parent; ROOT = HERE.parents[1]
sys.path.insert(0, str(ROOT / "scripts")); import kalshi_backtest as kb
K = json.load(open(ROOT / "data/kalshi.json")); WX = json.load(open(ROOT / "data/wx_now.json"))["games"]
H = json.load(open(HERE / "hist.json"))
GAMES = {"JACCHI": "JAX@CHI", "CINCLE": "CIN@CLE", "WASTEN": "WAS@TEN", "HOUPIT": "HOU@PIT"}
R = pd.read_parquet(HERE / "rec_games.parquet")
R = R[(R.season == 2026) & R.season_type.eq("REG")]
last_team = R.sort_values("week").groupby("pid").team.last()
s = R.groupby("pid").agg(name=("name", "first"), pos=("position", "first"), g=("game_id", "nunique"), tgt=("tgt", "sum"), yds=("yds", "sum"), ay=("ay", "sum"))
s["team"] = last_team; s["tpg"] = s.tgt / s.g; s["adot"] = s.ay / s.tgt
s = s[s.g >= 3]
s["rk"] = s.groupby(["team", "pos"]).tpg.rank(ascending=False, method="first")
s["role"] = np.select([(s.pos == "WR") & (s.rk == 1), (s.pos == "WR") & (s.rk == 2), (s.pos == "WR") & (s.rk >= 3), (s.pos == "TE") & (s.rk == 1), s.pos == "RB"],
                      ["WR1", "WR2", "WR3", "TE1", "RB"], "other")
ROLE = {kb.key(n): r for n, r in zip(s.name, s.to_dict("records"))}


def fee(c):
    n = max(1, round(25 / c)); return math.ceil(7 * n * c * (1 - c) - 1e-9) / 100 / n


def p_over(L, k):
    pts = sorted((x["strike"], ((x["bid"] or 0) + x["ask"]) / 2) for x in L if x.get("ask"))
    ks, ps = [p[0] for p in pts], [p[1] for p in pts]
    return float(np.interp(k, ks, ps)) if ks else None


rows = []
for pk, v in K["props"].items():
    ev = v["ev"][7:]
    if ev not in GAMES:
        continue
    w = WX[GAMES[ev]]; grp = "rain_wind10" if (w.get("wind") or 0) >= 10 else "rain"
    r = ROLE.get(kb.key(v["name"]))
    if not r or r["role"] not in ("WR1", "WR2", "WR3", "TE1"):
        continue
    for mk, stat in (("Rec yds", "yds"), ("Catches", "rec")):
        L = v.get(mk)
        if not isinstance(L, list):
            continue
        q = [x for x in L if x.get("bid")]
        if not q:
            continue
        x = min(q, key=lambda x: abs((1 - x["bid"]) - 0.6)); c = round(1 - x["bid"], 2)
        e = H[f"{r['role']}|{stat}|{grp}"]["eff"] / 100
        fh = 1 - p_over(L, x["strike"] / (1 + e / 2))
        rows.append({"game": GAMES[ev], "player": v["name"], "team": r["team"], "role": r["role"], "tgt_pg": round(r["tpg"], 1), "aDOT": round(r["adot"], 1),
                     "market": mk, "strike": x["strike"], "NO_now": c, "hist_eff%": round(100 * e, 1), "fair_half": round(fh, 2),
                     "max_NO": round(min(0.70, fh - fee(fh) - 0.02), 2), "fc_rain%": w.get("rain"), "fc_wind": w.get("wind")})
D = pd.DataFrame(rows).sort_values(["game", "role", "player"])
pd.set_option("display.width", 250); print(D.to_string(index=False))
D.to_csv(HERE / "week13_watch.csv", index=False)
