"""Kalshi 2025-26 market test for game-level weather ideas (totals ladder, spreads, moneylines), forecast-only weather.
Real two-sided quotes only (bid>0, spread<=8c), one bet per game per rule, taker fee ceil(7*C*p*(1-p)) per $25 order.
Timings: h3_24 = last hourly quote 3-24h before kickoff (day-1 forecast); d1_2 = last hourly/daily quote 24-48h out (day-2 forecast).
The 'line' = total/spread rung whose YES mid is closest to 50c at that time (never by volume).
  python -I mkt.py -> mkt.json, mkt_bets.csv.gz
"""
import collections, gzip, json, math, pathlib, sys
import numpy as np, pandas as pd
ROOT = pathlib.Path("/home/claude/oxtail-lab")
sys.path.insert(0, str(ROOT / "scripts")); sys.path.insert(0, str(ROOT / "research/rain_props"))
import kalshi_backtest as kb
from market_test import event_gid, gid_map, quote, fee
from hist_effects import labels
HERE = ROOT / "research/wx_score"
WIN = {"h3_24": (24, 3, False, "1"), "d1_2": (48, 24, True, "2")}


def main():
    M = json.load(gzip.open(ROOT / "data/kalshi_hist/markets.json.gz", "rt")); C = json.load(gzip.open(ROOT / "data/kalshi_hist/candles.json.gz", "rt"))
    GM = gid_map()
    W = pd.read_csv(ROOT / "research/rain_props/wx_games.csv"); W = pd.concat([W, labels(W)], axis=1).set_index("game_id")
    FC = json.loads((ROOT / "research/rain_props/fc_games.json").read_text())
    sched = pd.read_csv("/home/claude/rpdata/games.csv").set_index("game_id")
    dome_home = {"ARI", "ATL", "DAL", "DET", "HOU", "IND", "LV", "LA", "MIN", "NO"}
    ev = collections.defaultdict(lambda: collections.defaultdict(list))
    for t, m in M.items():
        s = m["series"]
        if s in ("KXNFLTOTAL", "KXNFLSPREAD", "KXNFLGAME") and t in C and m.get("result") in ("yes", "no"):
            gid = event_gid(m["event_ticker"], GM)
            if gid and gid in W.index:
                ev[gid][s].append(t)
    rows = []
    for gid, ss in ev.items():
        s0 = next(iter(ss.values()))[0]; kick = kb.kickoff(M[s0])
        g = sched.loc[gid]
        for when, (a, b, daily, fd) in WIN.items():
            lo, hi = kick - a * 3600, kick - b * 3600
            f = (FC.get(gid) or {}).get(fd) or {}
            base = {"gid": gid, "season": int(gid[:4]), "week": int(gid[5:7]), "when": when, "f_pp": f.get("pp"), "f_pr": f.get("precip"), "f_w": f.get("wind"),
                    "f_sn": f.get("snow"), "f_t": f.get("temp"), "total_line": g.total_line, "spread_line": g.spread_line,
                    "dome_vis": g.away_team in dome_home, **{k: bool(W.loc[gid, k]) for k in ["normal", "rain", "rain_wind10", "wind15any", "snow"]}}
            # totals ladder
            q = {}
            for t in ss.get("KXNFLTOTAL", []):
                x = quote(C[t], lo, hi, daily)
                if x and M[t].get("floor_strike") is not None:
                    q[t] = x
            if len(q) >= 2:
                tl = min(q, key=lambda t: abs(sum(q[t]) / 2 - 0.5)); line = M[tl]["floor_strike"]
                for k in (-7, -3, 0, 3, 6, 10):
                    tg = min(q, key=lambda t: abs(M[t]["floor_strike"] - (line + k)))
                    if abs(M[tg]["floor_strike"] - (line + k)) > 1.5:
                        continue
                    bid, ask = q[tg]; y = M[tg]["result"] == "yes"
                    for side, c, pay in (("under", 1 - bid, 1 - y), ("over", ask, y)):
                        rows.append({**base, "mkt": "total", "rung": k, "side": side, "c": round(c, 3), "pay": float(pay), "fee": fee(c), "kal_line": line, "strike": M[tg]["floor_strike"]})
            # spreads: rungs 'TEAM wins by over X'
            q = {}
            for t in ss.get("KXNFLSPREAD", []):
                x = quote(C[t], lo, hi, daily)
                if x and M[t].get("floor_strike") is not None:
                    q[t] = x
            if q:
                tl = min(q, key=lambda t: abs(sum(q[t]) / 2 - 0.5)); bid, ask = q[tl]
                if abs((bid + ask) / 2 - 0.5) <= 0.12:
                    y = M[tl]["result"] == "yes"; fav = tl.rsplit("-", 1)[1].rstrip("0123456789")
                    for side, c, pay in (("fav", ask, y), ("dog", 1 - bid, 1 - y)):
                        rows.append({**base, "mkt": "spread", "rung": M[tl]["floor_strike"], "side": side, "c": round(c, 3), "pay": float(pay), "fee": fee(c), "team": fav})
            # moneyline
            q = {}
            for t in ss.get("KXNFLGAME", []):
                x = quote(C[t], lo, hi, daily)
                if x:
                    q[t] = x
            if len(q) == 2:
                tf = max(q, key=lambda t: sum(q[t])); td = min(q, key=lambda t: sum(q[t]))
                if tf != td:
                    for side, t in (("fav", tf), ("dog", td)):
                        bid, ask = q[t]; y = M[t]["result"] == "yes"
                        rows.append({**base, "mkt": "ml", "rung": round((bid + ask) / 2, 2), "side": side, "c": round(ask, 3), "pay": float(y), "fee": fee(ask), "team": t.rsplit("-", 1)[1]})
    B = pd.DataFrame(rows)
    fsnow = (B.f_sn.fillna(0) > 0.3) | (B.f_t.fillna(60) <= 33)
    B["f_snow"] = fsnow
    B["f_bad"] = ((B.f_pp.fillna(0) >= 40) | (B.f_w.fillna(0) >= 10)) & ~fsnow          # the known total-under rule
    B["f_rain"] = ((B.f_pp.fillna(0) >= 60) | (B.f_pr.fillna(0) >= 2)) & ~fsnow
    B["f_rainwind"] = B.f_rain & (B.f_w.fillna(0) >= 10)
    B["f_wind15"] = (B.f_w.fillna(0) >= 15) & ~fsnow
    B["f_cold"] = (B.f_t.fillna(60) <= 32) & ~B.f_rain & ~(B.f_sn.fillna(0) > 0.3)
    B["f_normal"] = (B.f_pp.fillna(100) < 30) & (B.f_w.fillna(99) < 10) & ~fsnow
    B["all"] = True
    B["half"] = np.where(B.season == 2025, np.where(B.week <= 9, "25a", "25b"), np.where(B.week <= 9, "26a", "26b"))
    B["pnl"] = B.pay - B.c - B.fee; B["stake"] = B.c + B.fee
    B.to_csv(HERE / "mkt_bets.csv.gz", index=False)
    print(len(B), "rows", B.gid.nunique(), "games")


if __name__ == "__main__":
    main()
