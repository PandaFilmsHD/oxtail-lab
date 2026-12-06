"""Backtest against real Kalshi in-game prices (hourly candles, 2025 and 2026 seasons).

usage: python research/live_pace/kalshi_bt.py WORK_DIR GAMES_CSV  -> research/live_pace/results_kalshi.json

For every KXNFLTOTAL / KXNFLGAME market with an hourly candle that closes while the game is being played,
rebuild the box score from the plays whose wall-clock time (nflverse time_of_day) is 30s+ before the candle close,
then price the market three ways:
  prod  = live_kalshi.team_rem as shipped (pregame pace + score/clock)
  pace  = prod x the pace multiplier (totals) / + margin shift (moneyline), 'live' variant, fit only on seasons before the game
  market = Kalshi mid
Bets: buy the side whose model probability beats cost + taker fee ceil(7*C*p*(1-p)) cents by 5+ points.
"""
import sys, json, gzip, math, datetime
from pathlib import Path
import numpy as np
import pandas as pd
sys.path.insert(0, str(Path(__file__).resolve().parent))
import common as C
import model as M
from build import team_feats

WORK, GCSV = Path(sys.argv[1]), Path(sys.argv[2])
OUT = Path(__file__).resolve().parent
ROOT = C.ROOT
MK = json.load(gzip.open(ROOT / "data/kalshi_hist/markets.json.gz", "rt"))
CD = json.load(gzip.open(ROOT / "data/kalshi_hist/candles.json.gz", "rt"))
CO = json.loads((OUT / "coefs.json").read_text())
PAIRS = {int(k): np.array(v) for k, v in C.LM["team"]["pairs"].items()}
CHECKS = np.array(C.LM["check"])
ALT = {"JAX": ["JAX", "JAC"], "LA": ["LA", "LAR"], "WAS": ["WAS", "WSH"], "LV": ["LV"], "LAC": ["LAC"]}

P = pd.read_parquet(WORK / "plays_2025p.parquet")
_t = pd.to_datetime(P.time_of_day, utc=True, errors="coerce", format="ISO8601")
P["tod"] = (_t - pd.Timestamp("1970-01-01", tz="UTC")).dt.total_seconds()
G = pd.read_parquet(WORK / "games.parquet").set_index("game_id")
GC = pd.read_csv(GCSV, usecols=["game_id", "season", "gameday", "home_team", "away_team"])
GC = GC[GC.season >= 2025]
lookup = {}
for r in GC.itertuples():
    if r.game_id not in G.index:
        continue
    d = datetime.date.fromisoformat(r.gameday).strftime("%y%b%d").upper()
    for a in ALT.get(r.away_team, [r.away_team]):
        for h in ALT.get(r.home_team, [r.home_team]):
            lookup[(d, a + h)] = r.game_id

PL = {gid: g.sort_values("order").reset_index(drop=True) for gid, g in P.groupby("game_id")}


def raw_mu(hs, as_, secs, total, spread):
    bh, ba = C.prod_team_mu([hs], [as_], [secs], [total], [spread])
    near = int(CHECKS[np.abs(CHECKS - secs).argmin()])
    pm = PAIRS[near].mean(0)
    return bh[0] / pm[0], ba[0] / pm[1], PAIRS[near]


state_cache = {}


def state(gid, ts):
    key = (gid, ts)
    if key in state_cache:
        return state_cache[key]
    pl = PL.get(gid); out = None
    if pl is not None and pl.tod.notna().sum() > 20:
        tod = pl.tod.ffill().values
        i = int(np.searchsorted(tod, ts - 30, side="right"))     # plays [0, i) happened 30s+ before the candle close
        if 0 < i < len(pl) and tod[-1] > ts:
            secs = float(pl.game_seconds_remaining.values[i])
            if 300 <= secs <= 3300 and pl.qtr.values[i] <= 4:
                m = G.loc[gid]
                f = team_feats(pl.iloc[:i], m.home, m.away, -1)
                f.update(secs_left=secs, total_line=m.total_line, spread_line=m.spread_line, indoor=m.indoor, wind=m.wind, rain=m.rain,
                         season=int(m.season), home=m.home, away=m.away)
                f["as_"] = f["as"]
                out = f
    state_cache[key] = out
    return out


def kfee(c):
    return math.ceil(round(100 * 0.07 * c * (1 - c), 6)) / 100


def near_coef(block, secs):
    keys = sorted(int(k) for k in block)
    return block[str(min(keys, key=lambda t: abs(t - secs)))]


rows = []
for t, m in MK.items():
    ser = m["series"]
    if ser not in ("KXNFLTOTAL", "KXNFLGAME") or m.get("result") not in ("yes", "no") or t not in CD:
        continue
    ev = m["event_ticker"].split("-")[1]
    gid = lookup.get((ev[:7], ev[7:]))
    if not gid:
        continue
    for r in CD[t].get("h") or []:
        try:
            ts, bid, ask = int(r[0]), float(r[1]), float(r[2])
        except (TypeError, ValueError):
            continue
        if not (0 < bid < ask < 1) or ask - bid > 0.10:
            continue
        s = state(gid, ts)
        if not s:
            continue
        mh, ma, pr = raw_mu(s["hs"], s["as"], s["secs_left"], s["total_line"], s["spread_line"])
        upto = "thru2024" if s["season"] == 2025 else "thru2025"
        ct = near_coef(CO["total_" + upto]["live"], s["secs_left"])
        x = (M.total_features(s, "live")[0] - np.array(ct["mean"])) / np.array(ct["sd"])
        k = min(max(math.exp(ct["icpt"] + float(np.array(ct["coef"]) @ x)), ct["clip"][0]), ct["clip"][1])
        cm = near_coef(CO["margin_" + upto]["live"], s["secs_left"])
        xm = (M.margin_features(s, True)[0] - np.array(cm["mean"])) / np.array(cm["sd"])
        shift = min(max(cm["icpt"] + float(np.array(cm["coef"]) @ xm), cm["clip"][0]), cm["clip"][1])
        rh, ra = mh * pr[:, 0], ma * pr[:, 1]
        if ser == "KXNFLTOTAL":
            L = m.get("floor_strike")
            if L is None:
                continue
            now = s["hs"] + s["as"]
            if now > L:
                continue          # already over: settled in effect
            p_prod = float(np.mean(now + rh + ra > L)); p_pace = float(np.mean(now + k * (rh + ra) > L))
            kind = "total"; extra = {"line": L, "mult": round(k, 3), "now": now}
        else:
            tm = t.rsplit("-", 1)[-1]
            tm = {"JAC": "JAX", "LAR": "LA", "WSH": "WAS"}.get(tm, tm)
            if tm not in (s["home"], s["away"]):
                continue
            sg = 1 if tm == s["home"] else -1
            mg = sg * ((s["hs"] - s["as"]) + rh - ra)
            mg2 = mg + sg * shift
            p_prod = float(np.mean(mg > 0.5) + 0.5 * np.mean(np.abs(mg) <= 0.5)); p_pace = float(np.mean(mg2 > 0.5) + 0.5 * np.mean(np.abs(mg2) <= 0.5))
            kind = "ml"; extra = {"team": tm, "shift": round(shift, 2)}
        rows.append({"ticker": t, "game": gid, "ts": ts, "kind": kind, "bid": bid, "ask": ask, "y": 1.0 if m["result"] == "yes" else 0.0,
                     "secs": s["secs_left"], "p_prod": p_prod, "p_pace": p_pace, "season": s["season"], **extra})
R = pd.DataFrame(rows)
R["mid"] = (R.bid + R.ask) / 2
print("priced rows", len(R), R.groupby("kind").game.nunique().to_dict(), flush=True)
res = {"rows": int(len(R)), "games": R.groupby("kind").game.nunique().to_dict(), "seasons": sorted(R.season.unique().tolist())}

# 1) who predicts settlement better at the same moments: market mid, prod, pace
cal = {}
for kind in ("total", "ml"):
    d = R[(R.kind == kind) & R.mid.between(0.03, 0.97)]
    cal[kind] = {"n": int(len(d)), "games": int(d.game.nunique()),
                 **{k: round(C.logloss(d[c].values, d.y.values), 4) for k, c in (("market", "mid"), ("prod", "p_prod"), ("pace", "p_pace"))},
                 "brier": {k: round(float(np.mean((d[c] - d.y) ** 2)), 4) for k, c in (("market", "mid"), ("prod", "p_prod"), ("pace", "p_pace"))}}
res["logloss_same_moments"] = cal


# 2) betting rule
def bets(d, pcol, edge=0.05, lo=0.05, hi=0.95, per="game_hour"):
    out = []
    for _, r in d.iterrows():
        for side, p, c in (("yes", r[pcol], r.ask), ("no", 1 - r[pcol], 1 - r.bid)):
            if not lo <= c <= hi:
                continue
            e = p - c - kfee(c)
            if e >= edge:
                win = r.y == 1 if side == "yes" else r.y == 0
                out.append({"game": r.game, "ts": r.ts, "ticker": r.ticker, "side": side, "c": c, "e": e, "stake": c + kfee(c),
                            "pnl": (1 - c - kfee(c)) if win else -(c + kfee(c)), "kind": r.kind})
    B = pd.DataFrame(out)
    if B.empty:
        return {"n": 0}
    if per == "game_hour":
        B = B.sort_values("e", ascending=False).drop_duplicates(["game", "ts", "kind"])
    elif per == "game":                                    # production-like: first qualifying bet per game per line type
        B = B.sort_values(["ts", "e"], ascending=[True, False]).drop_duplicates(["game", "kind"])
    roi = B.pnl.sum() / B.stake.sum()
    return {"n": int(len(B)), "games": int(B.game.nunique()), "win_rate": round(float((B.pnl > 0).mean()) * 100, 1),
            "avg_cost": round(float(B.c.mean()), 3), "roi_pct": round(float(roi) * 100, 1), "units": round(float(B.pnl.sum()), 2),
            "roi_95": C.boot_ci(B.game.values, B.pnl.values, B.stake.values)}


bt = {}
for kind in ("total", "ml"):
    d = R[R.kind == kind]
    for pcol in ("p_prod", "p_pace"):
        for per in ("game_hour", "game"):
            bt[f"{kind}|{pcol}|{per}|edge5"] = bets(d, pcol, 0.05, per=per)
            bt[f"{kind}|{pcol}|{per}|edge5|max55c"] = bets(d, pcol, 0.05, hi=0.55, per=per)
        bt[f"{kind}|{pcol}|game_hour|edge10"] = bets(d, pcol, 0.10)
res["bets"] = bt
# 3) the CIN@CLE pattern: how often did prod's under 'edge' grow as the game ran hot, and what happened
d = R[(R.kind == "total")].copy()
d["gap_prod"] = d.p_prod - d.mid; d["gap_pace"] = d.p_pace - d.mid
res["avg_abs_gap_vs_market"] = {"prod": round(float(d.gap_prod.abs().mean()), 3), "pace": round(float(d.gap_pace.abs().mean()), 3)}
res["mult_summary"] = {"mean": round(float(d["mult"].mean()), 3), "p05": round(float(d["mult"].quantile(0.05)), 3), "p95": round(float(d["mult"].quantile(0.95)), 3)}
R.to_parquet(WORK / "kalshi_rows.parquet")
(OUT / "results_kalshi.json").write_text(json.dumps(res, indent=1, default=float))
print(json.dumps(res, indent=1, default=float))
