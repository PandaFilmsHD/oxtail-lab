"""Week 13 2026 rain games: RB board on Kalshi (data/kalshi.json) + role/weight/spread context, and the candidate RB bets.
Rules (bet 1-2 days or 3-24h before kickoff; only if day-1/day-2 forecast still shows rain prob >= 60% for the game window, not snow):
  R1 (PROMISING) bell-cow RB rush yds UNDER, rung whose NO price is nearest 50c (40-60c). Bell cow = >=60% of team RB carries or >=15 carries/game so far.
  R2 (PROMISING, refines rain_props rule C) bell-cow or power (>=225 lb) RB rec yds UNDER, rung nearest 50c (40-60c).
Max price = 50c rung backtest win rate (shrunk halfway to 50%) minus fee minus 2c.
  python -I research/wx_rb/apply13.py JACCHI CINCLE WASTEN HOUPIT
"""
import json, math, pathlib, sys
import numpy as np, pandas as pd
HERE = pathlib.Path(__file__).parent; ROOT = HERE.parents[1]
sys.path.insert(0, str(ROOT / "scripts")); import kalshi_backtest as kb
K = json.load(open(ROOT / "data/kalshi.json"))
S = pd.read_csv("/home/claude/rpdata/sp/w_2026.csv", usecols=["player_display_name", "position", "team", "week", "season_type", "carries", "rushing_yards", "targets", "receptions", "receiving_yards"], low_memory=False)
S = S[(S.position == "RB") & (S.season_type == "REG")].copy(); S["k"] = S.player_display_name.map(kb.key)
tc = S.groupby(["team", "week"]).carries.transform("sum"); S["share"] = S.carries / tc
last_team = S.sort_values("week").groupby("k").team.last()
agg = S.groupby("k").agg(g=("week", "nunique"), car=("carries", "mean"), share=("share", "mean"), ryds=("rushing_yards", "mean"), tgt=("targets", "mean"),
                         rec=("receptions", "mean"), recyds=("receiving_yards", "mean"), last_wk=("week", "max"))
P = pd.read_parquet("/home/claude/sa_raw/players.parquet", columns=["display_name", "weight", "position"])
WT = P[P.position == "RB"].assign(k=lambda d: d.display_name.map(kb.key)).drop_duplicates("k").set_index("k").weight
G = pd.read_csv("/home/claude/rpdata/games.csv"); G = G[(G.season == 2026) & (G.week == 13)]
SPR = {}
for _, r in G.iterrows():
    SPR[r.home_team] = r.spread_line; SPR[r.away_team] = -r.spread_line
WIN = {"R1": 0.667, "R2": 0.68}   # d1_2 / h3_24 backtest win rates at ~50c (bell-cow rush under 66.7-67.7%; power/bell rec yds under 68-74%)


def fee(c):
    n = max(1, round(25 / c)); return math.ceil(7 * n * c * (1 - c) - 1e-9) / 100 / n


rows = []
for pk, v in K["props"].items():
    ev = v["ev"][7:]
    if ev not in sys.argv[1:]:
        continue
    k = kb.key(v["name"])
    if k not in agg.index:
        continue
    a = agg.loc[k]; team = last_team[k]
    bell = bool(a.share >= 0.6 or a.car >= 15); power = bool(WT.get(k, 0) >= 225)
    for mk, rule in [("Rush yds", "R1"), ("Rec yds", "R2"), ("Catches", "-")]:
        L = [x for x in v.get(mk, []) if x.get("bid")]
        if not L:
            continue
        x = min(L, key=lambda x: abs((1 - x["bid"]) - 0.5)); c = round(1 - x["bid"], 2)
        qual = (rule == "R1" and bell) or (rule == "R2" and (bell or power))
        p = 0.5 + (WIN.get(rule, 0.5) - 0.5) / 2
        cap = round(min(0.60, p - fee(p) - 0.02), 2)
        rows.append({"game": ev, "player": v["name"], "team": team, "wt": WT.get(k), "spread": SPR.get(team), "car_pg": round(a.car, 1), "share": round(a.share, 2),
                     "ryds_pg": round(a.ryds, 1), "recyds_pg": round(a.recyds, 1), "last_wk": int(a.last_wk), "bell": bell, "power": power, "market": mk, "rule": rule if qual else "-",
                     "strike": x["strike"], "no_now": c, "yes_ask": x.get("ask"), "max_no": cap if qual else None, "bet": bool(qual and abs(c - 0.5) <= 0.10 and c <= cap)})
R = pd.DataFrame(rows).sort_values(["game", "team", "player", "market"])
pd.set_option("display.width", 260); print(R.to_string(index=False))
R.to_csv(HERE / "week13_rb.csv", index=False)
