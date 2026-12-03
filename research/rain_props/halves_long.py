"""2018-2025 pbp: first-half vs second-half points, longest reception, and team sacks/fumbles/INT by weather group.
Uses wx_games.csv labels (same as hist_effects.py). Prints a table, writes halves_long.json.
  python research/rain_props/halves_long.py
"""
import json, os, pathlib, sys
import numpy as np, pandas as pd
sys.path.insert(0, str(pathlib.Path(__file__).parent))
from hist_effects import labels
HERE = pathlib.Path(__file__).parent
PBP = os.environ.get("PBPDIR", "/home/claude/sa_raw")
W = pd.read_csv(HERE / "wx_games.csv"); W = pd.concat([W, labels(W)], axis=1)
P = pd.concat([pd.read_parquet(f"{PBP}/pbp_{y}.parquet", columns=["game_id", "game_half", "qtr", "total_home_score", "total_away_score", "receiver_player_id",
               "complete_pass", "yards_gained", "posteam", "sack", "fumble_lost", "interception", "play_type", "season"]) for y in range(2018, 2026)])
end = P.groupby(["game_id"]).agg(h=("total_home_score", "max"), a=("total_away_score", "max"))
h1 = P[P.game_half == "Half1"].groupby("game_id").agg(h1=("total_home_score", "max"), a1=("total_away_score", "max"))
g = end.join(h1).dropna(); g["p1"] = g.h1 + g.a1; g["p2"] = g.h + g.a - g.p1
g = g.join(W.set_index("game_id")[["total_line", "normal", "rain", "heavy_rain", "rain_wind10", "wind15any", "snow", "light_rain"]], how="inner")
res = {}
for c in ["normal", "light_rain", "rain", "heavy_rain", "rain_wind10", "wind15any", "snow"]:
    z = g[g[c]]
    res[f"halves|{c}"] = {"n": len(z), "pts_vs_line": round(((z.h + z.a) / z.total_line).mean(), 3), "h1_vs_halfline": round((z.p1 / (z.total_line / 2)).mean(), 3),
                          "h2_vs_halfline": round((z.p2 / (z.total_line / 2)).mean(), 3), "share_h1": round(z.p1.sum() / (z.p1 + z.p2).sum(), 3),
                          "under_full": round(100 * ((z.h + z.a) < z.total_line).mean(), 1), "under_h1_halfline": round(100 * (z.p1 < z.total_line / 2 * 0.98).mean(), 1)}
# longest reception per player-game for WRs with prior avg >= 5 targets: compare to season-to-date avg longest
c = P[(P.complete_pass == 1) & P.receiver_player_id.notna()]
L = c.groupby(["game_id", "receiver_player_id"]).yards_gained.max().rename("long").reset_index()
tg = P[P.receiver_player_id.notna() & (P.play_type == "pass")].groupby(["game_id", "receiver_player_id"]).size().rename("tg").reset_index()
L = tg.merge(L, how="left").fillna({"long": 0})
L["season"] = L.game_id.str[:4].astype(int); L["wk"] = L.game_id.str[5:7].astype(int)
L = L.sort_values(["receiver_player_id", "season", "wk"])
gb = L.groupby(["receiver_player_id", "season"])
L["e_long"] = gb.long.transform(lambda s: s.shift().expanding().mean()); L["e_tg"] = gb.tg.transform(lambda s: s.shift().expanding().mean())
L["n"] = gb.cumcount()
L = L[(L.n >= 3) & (L.e_tg >= 5)].merge(W[["game_id", "normal", "rain", "heavy_rain", "rain_wind10", "wind15any", "snow"]], on="game_id")
for c_ in ["normal", "rain", "heavy_rain", "rain_wind10", "wind15any", "snow"]:
    z = L[L[c_]]
    res[f"long_rec|{c_}"] = {"n": len(z), "ratio": round(z.long.sum() / z.e_long.sum(), 3), "under_rate": round(100 * (z.long < z.e_long).mean(), 1),
                             "p_20plus": round(100 * (z.long >= 20).mean(), 1)}
# team turnovers / sacks per team-game
tm = P[P.posteam.notna()].groupby(["game_id", "posteam"]).agg(sack=("sack", "sum"), fl=("fumble_lost", "sum"), intc=("interception", "sum")).reset_index()
tm = tm.merge(W[["game_id", "normal", "rain", "heavy_rain", "rain_wind10", "wind15any", "snow"]], on="game_id")
for c_ in ["normal", "rain", "heavy_rain", "rain_wind10", "wind15any", "snow"]:
    z = tm[tm[c_]]
    res[f"team_to|{c_}"] = {"n": len(z), "sacks": round(z.sack.mean(), 2), "fumbles_lost": round(z.fl.mean(), 2), "ints": round(z.intc.mean(), 2)}
for k, v in res.items():
    print(k, v)
json.dump(res, open(HERE / "halves_long.json", "w"), indent=0)
