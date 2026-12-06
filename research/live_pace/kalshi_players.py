"""Kalshi check for live player yardage props (KXNFLPASSYDS / KXNFLRSHYDS / KXNFLRECYDS, hourly candles, 2025-26).

usage: python research/live_pace/kalshi_players.py WORK_DIR RAW_DIR -> research/live_pace/results_kalshi_players.json
prod = live_kalshi.player_p as shipped (6-game baseline stands in for the props_lab projection);
flow = prod mean x the usage/efficiency multiplier from coefs_players.json (fit only on seasons before the game), same outcome spread.
"""
import sys, json, gzip, math, re, datetime
from pathlib import Path
import numpy as np
import pandas as pd
sys.path.insert(0, str(Path(__file__).resolve().parent))
import common as C

WORK, RAW = Path(sys.argv[1]), Path(sys.argv[2])
OUT = Path(__file__).resolve().parent
ROOT = C.ROOT
MK = json.load(gzip.open(ROOT / "data/kalshi_hist/markets.json.gz", "rt"))
CD = json.load(gzip.open(ROOT / "data/kalshi_hist/candles.json.gz", "rt"))
CP = json.loads((OUT / "coefs_players.json").read_text())
SER = {"KXNFLPASSYDS": "pass_yds", "KXNFLRSHYDS": "rush_yds", "KXNFLRECYDS": "rec_yds"}
POS = {"rush_yds": ["RB", "QB", "WR"], "rec_yds": ["WR", "TE", "RB"], "pass_yds": ["QB"]}
BU = {"rush_yds": "b_car", "rec_yds": "b_tgt", "pass_yds": "b_att"}
NK = lambda n: re.sub(r"[^a-z]", "", re.sub(r"\b(jr|sr|ii|iii|iv|v)\b\.?", "", (n or "").lower()))
ALT = {"JAX": ["JAX", "JAC"], "LA": ["LA", "LAR"], "WAS": ["WAS", "WSH"]}

P = pd.read_parquet(WORK / "plays_2025p.parquet")
_t = pd.to_datetime(P.time_of_day, utc=True, errors="coerce", format="ISO8601")
P["tod"] = (_t - pd.Timestamp("1970-01-01", tz="UTC")).dt.total_seconds()
P = P[P.season_type == "REG"]
G = pd.read_parquet(WORK / "games.parquet").set_index("game_id")
GC = pd.read_csv(RAW / "games.csv", usecols=["game_id", "season", "gameday", "home_team", "away_team"])
lookup = {}
for r in GC[GC.season >= 2025].itertuples():
    d = datetime.date.fromisoformat(r.gameday).strftime("%y%b%d").upper()
    for a in ALT.get(r.away_team, [r.away_team]):
        for h in ALT.get(r.home_team, [r.home_team]):
            lookup[(d, a + h)] = r.game_id
J = pd.read_parquet(WORK / "player_snaps.parquet")
J = J[J.season >= 2025].drop_duplicates(["game_id", "pid"])
names = pd.concat([pd.read_csv(f, usecols=["player_id", "player_display_name"]) for f in sorted(RAW.glob("stats_player_week_202[56].csv"))]).drop_duplicates("player_id")
J = J.merge(names, left_on="pid", right_on="player_id", how="left", suffixes=("", "_n"))
J["nk"] = J.player_display_name.map(NK)
JI = {(r.game_id, r.nk): r for r in J.itertuples()}
PL = {gid: g.sort_values("order").reset_index(drop=True) for gid, g in P.groupby("game_id")}


def kfee(c):
    return math.ceil(round(100 * 0.07 * c * (1 - c), 6)) / 100


cache = {}


def pstate(gid, ts, pid, team, st):
    pl = PL.get(gid)
    if pl is None or pl.tod.notna().sum() < 20:
        return None
    tod = pl.tod.ffill().values
    i = int(np.searchsorted(tod, ts - 30, side="right"))
    if not (0 < i < len(pl)) or tod[-1] <= ts:
        return None
    secs = float(pl.game_seconds_remaining.values[i])
    if not (300 <= secs <= 3300) or pl.qtr.values[i] > 4:
        return None
    b = pl.iloc[:i]
    q = b[((b["rush"] == 1) | (b["pass"] == 1)) & (b.two_point_attempt != 1) & (b.play_deleted != 1)]
    if st == "pass_yds":
        x = q[(q.passer_player_id == pid) & (q.pass_attempt == 1)]; v = x.passing_yards.fillna(0)
    elif st == "rush_yds":
        x = q[q.rusher_player_id == pid]; v = x.rushing_yards.fillna(0)
    else:
        x = q[q.receiver_player_id == pid]; v = x.receiving_yards.fillna(0)
    t = q[q.posteam == team]
    hs = float(b.total_home_score.ffill().fillna(0).iloc[-1]); as_ = float(b.total_away_score.ffill().fillna(0).iloc[-1])
    return {"secs": secs, "so_far": float(v.sum()), "use": float(len(x)), "epa": float(x.epa.fillna(0).sum()),
            "t_plays": float(len(t)), "t_yds": float(t.yards_gained.fillna(0).sum()), "t_pass": float(t["pass"].fillna(0).sum()), "hs": hs, "as": as_}


rows = []
for tk, m in MK.items():
    st = SER.get(m["series"])
    if not st or m.get("result") not in ("yes", "no") or tk not in CD or m.get("floor_strike") is None:
        continue
    ev = m["event_ticker"].split("-")[1]
    gid = lookup.get((ev[:7], ev[7:]))
    if not gid or gid not in PL:
        continue
    r0 = JI.get((gid, NK((m.get("title") or "").split(":")[0])))
    if r0 is None or r0.position not in POS[st] or r0.n < 3 or not (getattr(r0, "b_" + st) > 0.5) or pd.isna(getattr(r0, BU[st])):
        continue
    g = G.loc[gid]
    for c in CD[tk].get("h") or []:
        try:
            ts, bid, ask = int(c[0]), float(c[1]), float(c[2])
        except (TypeError, ValueError):
            continue
        if not (0 < bid < ask < 1) or ask - bid > 0.10:
            continue
        s = pstate(gid, ts, r0.pid, r0.posteam, st)
        if not s:
            continue
        need = m["floor_strike"] - s["so_far"]
        if need < 0:
            continue
        f = s["secs"] / 3600; el = 1 - f
        home = r0.posteam == g.home
        mg = (s["hs"] - s["as"]) if home else (s["as"] - s["hs"])
        base = getattr(r0, "b_" + st)
        M = C.LM["players"][st][r0.position]; cc = M["c"]
        today = math.log((s["so_far"] + cc) / (base * el + cc)); d7 = max(-24, min(24, mg)) / 7
        mu = math.exp(M["icpt"] + float(np.array(M["coef"]) @ np.array([d7, d7 * el, math.log(f), today, today * el]))) * base * f
        T = min((2700, 1800, 900), key=lambda t: abs(t - s["secs"]))
        cf = CP[st]["thru2024" if g.season == 2025 else "thru2025"][str(T)]
        bu = max(getattr(r0, BU[st]), 0.3); ypu = base / bu
        fe = {"usage_vs_norm": math.log((s["use"] + 1) / (bu * el + 1)),
              "yds_per_use_vs_norm": ((s["so_far"] + 4 * ypu) / (s["use"] + 4)) / max(ypu, 0.5) - 1,
              "epa_per_use": s["epa"] / (s["use"] + 3),
              "team_plays_pm": s["t_plays"] / (el * 60) - 1.03,
              "team_ypp": (s["t_yds"] / max(s["t_plays"], 1) - 5.3) * min(1, s["t_plays"] / 20),
              "team_pass_rate": (s["t_pass"] / max(s["t_plays"], 1) - 0.6) * min(1, s["t_plays"] / 20),
              "team_implied": (((g.total_line + g.spread_line) / 2 if home else (g.total_line - g.spread_line) / 2) - 22) / 7}
        for p_ in POS[st][1:]:
            fe["is_" + p_] = float(r0.position == p_)
        x = (np.array([fe[k] for k in cf["feats"]]) - np.array(cf["mean"])) / np.array(cf["sd"])
        k = min(max(math.exp(cf["icpt"] + float(np.array(cf["coef"]) @ x)), cf["clip"][0]), cf["clip"][1])

        def pp(mu_):
            mb = 0 if mu_ < M["mu_cut"][0] else 1 if mu_ < M["mu_cut"][1] else 2
            fb = 0 if f < 0.3 else 1 if f < 0.6 else 2
            qv = M["q"].get(f"{mb}{fb}") or next(iter(M["q"].values()))
            return min(0.995, max(0.005, 1 - float(np.interp(need / max(mu_, 1e-6), qv, C.LM["qs"], left=0.0, right=1.0))))
        rows.append({"ticker": tk, "game": gid, "ts": ts, "stat": st, "bid": bid, "ask": ask, "y": 1.0 if m["result"] == "yes" else 0.0,
                     "p_prod": pp(mu), "p_flow": pp(mu * k), "mult": k, "secs": s["secs"]})
R = pd.DataFrame(rows); R["mid"] = (R.bid + R.ask) / 2
print("rows", len(R), flush=True)
res = {"rows": int(len(R)), "games": int(R.game.nunique()), "logloss_same_moments": {}, "bets": {}}
for st in list(SER.values()) + ["all"]:
    d = R if st == "all" else R[R.stat == st]
    d = d[d.mid.between(0.03, 0.97)]
    res["logloss_same_moments"][st] = {"n": int(len(d)), "games": int(d.game.nunique()),
                                       **{k: round(C.logloss(d[c].values, d.y.values), 4) for k, c in (("market", "mid"), ("prod", "p_prod"), ("flow", "p_flow"))}}


def bets(d, pcol, edge, hi=0.95):
    out = []
    for r in d.itertuples():
        for side, p, c in (("yes", getattr(r, pcol), r.ask), ("no", 1 - getattr(r, pcol), 1 - r.bid)):
            if 0.05 <= c <= hi and p - c - kfee(c) >= edge:
                win = (r.y == 1) if side == "yes" else (r.y == 0)
                out.append({"game": r.game, "tk": r.ticker, "ts": r.ts, "e": p - c - kfee(c), "c": c, "stake": c + kfee(c),
                            "pnl": (1 - c - kfee(c)) if win else -(c + kfee(c))})
    B = pd.DataFrame(out)
    if B.empty:
        return {"n": 0}
    B = B.sort_values("ts").drop_duplicates("tk")            # first qualifying bet per market
    return {"n": int(len(B)), "games": int(B.game.nunique()), "win_rate": round(float((B.pnl > 0).mean()) * 100, 1), "avg_cost": round(float(B.c.mean()), 3),
            "roi_pct": round(float(B.pnl.sum() / B.stake.sum()) * 100, 1), "roi_95": C.boot_ci(B.game.values, B.pnl.values, B.stake.values)}


for st in SER.values():
    d = R[R.stat == st]
    for pcol in ("p_prod", "p_flow"):
        res["bets"][f"{st}|{pcol}|edge5"] = bets(d, pcol, 0.05)
        res["bets"][f"{st}|{pcol}|edge12|max55c"] = bets(d, pcol, 0.12, 0.55)
(OUT / "results_kalshi_players.json").write_text(json.dumps(res, indent=1))
print(json.dumps(res, indent=1))
