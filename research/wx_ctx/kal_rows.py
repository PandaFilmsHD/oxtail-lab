"""Build one row per (Kalshi NFL total event, timing, rung offset, side) with real two-sided quotes, 2025-26.
Context: forecast at that lead (open-meteo previous runs, fc_prevruns.json = copy of the wx_lead cache), measured weather (wx_games.csv),
nflverse game info (closing book total, spread, teams), Kalshi line at each time.
  timings L (hours before kickoff): 144,120,96,72,48,24,12,6,2,1   and in-game: -1 (kick+60m), -2 (kick+120m)
  offsets vs the 50c line: 0, +1.5, +3, +4.5, +6, +10 (NO = under) and 0, -3 (YES = over at line / at line-3, i.e. over a lower number)
Cost: NO = 1 - yes bid, YES = yes ask; + taker fee ceil(7*n*p*(1-p)) cents on a $25 order.  One row per event/L/offset/side.
  python -I research/wx_ctx/kal_rows.py -> research/wx_ctx/kal_rows.csv.gz
"""
import gzip, json, math, sys, collections
import pandas as pd
sys.path.insert(0, "/home/claude/oxtail-lab/scripts")
import kalshi_backtest as kb
from props_lab import LOC, ROOF
R = "/home/claude/oxtail-lab/"
M = json.load(gzip.open(R + "data/kalshi_hist/markets.json.gz", "rt"))
C = json.load(gzip.open(R + "data/kalshi_hist/candles.json.gz", "rt"))
FC = json.load(open(R + "research/wx_ctx/fc_prevruns.json"))
FCG = json.load(open(R + "research/rain_props/fc_games.json"))
W = pd.read_csv(R + "research/rain_props/wx_games.csv").set_index("game_id")
G = pd.read_csv("/home/claude/rpdata/games.csv")
G = G[G.season >= 2025]
ev = collections.defaultdict(list)
for t, m in M.items():
    if m["series"] == "KXNFLTOTAL" and t in C and m.get("result") in ("yes", "no") and m.get("floor_strike") is not None:
        ev[m["event_ticker"]].append(t)


TEAMS = set(LOC) | set(ROOF) | {"ARI","ATL","DAL","DET","HOU","IND","LV","LA","LAC","MIN","NO","JAX","MIA","TB","SF","SEA","NE","NYG","NYJ","GB","KC","PHI","PIT","TEN","WAS","CLE","CIN","BAL","BUF","CAR","CHI","DEN"}


def teams_of(e):
    teams = e.split("-")[1][7:]
    for a, b in kb.FIX.items(): teams = teams.replace(a, b)
    for n in (2, 3):
        if teams[-n:] in TEAMS and teams[:-n] in TEAMS: return teams[:-n], teams[-n:]
    return None, None


def quote(t, when, maxage):
    best = None
    for r in (C[t].get("h") or []) + (C[t].get("d") or []):
        b, a = kb.f(r[1]), kb.f(r[2])
        if r[0] <= when and b and a and 0 < b < a < 1 and a - b <= 0.10:
            if best is None or r[0] > best[0]: best = r
    if not best or when - best[0] > maxage: return None
    return kb.f(best[1]), kb.f(best[2])


def cost(c):
    n = max(1, round(25 / c)); return c + math.ceil(7 * n * c * (1 - c) - 1e-9) / 100 / n


rows = []
for e, ts_ in ev.items():
    away, home = teams_of(e)
    if not home: continue
    kick = kb.kickoff(M[ts_[0]])
    season = int(pd.Timestamp(kick, unit="s").year) - (1 if pd.Timestamp(kick, unit="s").month < 8 else 0)
    g = G[(G.season == season) & (G.home_team == home) & (G.away_team == away)]
    g = g.iloc[0] if len(g) else None
    gid = g.game_id if g is not None else None
    fin = sum(1 for t in ts_ if M[t]["result"] == "yes")
    F = FC.get(f"{home}|{int(kick)}") or {}
    for L in (144, 120, 96, 72, 48, 24, 12, 6, 2, 1, -1, -2):
        when = kick - L * 3600
        maxage = 30 * 3600 if L >= 24 else (6 * 3600 if L >= 6 else 1.6 * 3600)
        Q = {t: quote(t, when, maxage) for t in ts_}
        Q = {t: v for t, v in Q.items() if v}
        if len(Q) < 2: continue
        tl = min(Q, key=lambda t: abs(sum(Q[t]) / 2 - 0.5)); line = M[tl]["floor_strike"]
        if abs(sum(Q[tl]) / 2 - 0.5) > 0.12: continue
        d = max(1, math.ceil(L / 24)) if L > 0 else 1
        w = F.get(str(d)) or {}
        for side, off in [("no", 0), ("no", 1.5), ("no", 3), ("no", 4.5), ("no", 6), ("no", 10), ("yes", 0), ("yes", -3)]:
            tgt = min(Q, key=lambda t: abs(M[t]["floor_strike"] - (line + off)))
            if abs(M[tgt]["floor_strike"] - (line + off)) > (1.5 if abs(off) >= 6 else 1.0): continue
            b, a = Q[tgt]
            c = 1 - b if side == "no" else a
            if not (0.05 <= c <= 0.95): continue
            win = (M[tgt]["result"] == "no") == (side == "no")
            k = cost(c)
            rows.append(dict(e=e, gid=gid, season=season, home=home, away=away, kick=kick, L=L, side=side, off=off, strike=M[tgt]["floor_strike"],
                             line=line, c=round(c, 3), cost=round(k, 4), win=int(win), pnl=round(int(win) - k, 4),
                             f_wind=w.get("wind"), f_rain=w.get("rain"), f_snow=w.get("snow"), outdoor=home not in ROOF))
df = pd.DataFrame(rows)
# extra context
gi = G.set_index("game_id")
df["book_total"] = df.gid.map(gi.total_line); df["book_spread"] = df.gid.map(gi.spread_line); df["final"] = df.gid.map(gi.total)
df["week"] = df.gid.map(gi.week); df["weekday"] = df.gid.map(gi.weekday); df["gametime"] = df.gid.map(gi.gametime)
for c in ["precip_mm", "wind", "snow_cm", "temp", "gust"]:
    df["m_" + c] = df.gid.map(W[c]) if c in W else None
df["fc_temp1"] = df.gid.map(lambda g: ((FCG.get(g) or {}).get("1") or {}).get("temp") if g else None)
df["fc_precip1"] = df.gid.map(lambda g: ((FCG.get(g) or {}).get("1") or {}).get("precip") if g else None)
df.to_csv(R + "research/wx_ctx/kal_rows.csv.gz", index=False)
print(len(df), "rows", df.e.nunique(), "events", df[df.outdoor].e.nunique(), "outdoor; with gid", df.gid.notna().mean())
