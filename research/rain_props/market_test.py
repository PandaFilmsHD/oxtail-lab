"""Market test 2025-26: do Kalshi player-prop prices already account for weather?
For every player-market-game (one bet per player x market x game) in outdoor games, buy one side at REAL two-sided prices
(bid>0, spread<=8c) on the rung nearest a target price (50c or 60c), at three timings:
  kick : last hourly quote before kickoff (<=3h old)     h3_24 : last hourly quote 3-24h before kickoff
  d1_2 : last hourly/daily quote 24-48h before kickoff
Under = buy NO at 1 - yes_bid; Over = buy YES at the ask. Taker fee ceil(7*C*p*(1-p)) cents per $25 order. Voids settle at settlement value.
Weather groups (both hindsight-measured and pre-game forecast):
  measured (ERA5, wx_games.csv): rain >=2mm in game window, heavy >=4mm, rain_wind10, light 0.5-2mm, normal
  forecast day-1 (fc_games.json): f_rain = precip prob >=60% or forecast precip >=2mm (no snow); f_rainwind = f_rain & wind>=10;
                                  f_wind15 = forecast wind >=15 dry; f_normal = pp<30, wind<10
  forecast day-2 used for the d1_2 timing.
  python research/rain_props/market_test.py   -> market_test.json (+ bets_*.csv.gz for inspection)
"""
import collections, datetime as dt, gzip, json, math, pathlib, re, sys
import numpy as np, pandas as pd
HERE = pathlib.Path(__file__).parent; ROOT = HERE.parents[1]
sys.path.insert(0, str(ROOT / "scripts")); sys.path.insert(0, str(HERE))
import kalshi_backtest as kb
from hist_effects import labels
from props_lab import ROOF
RP = pathlib.Path("/home/claude/rpdata")
SER = {"KXNFLPASSYDS": "pass_yds", "KXNFLPASSTDS": "pass_tds", "KXNFLRECYDS": "rec_yds", "KXNFLREC": "rec", "KXNFLRSHYDS": "rush_yds", "KXNFLANYTD": "td"}
MON = {m: i + 1 for i, m in enumerate("JAN FEB MAR APR MAY JUN JUL AUG SEP OCT NOV DEC".split())}
NORM = {"JAC": "JAX", "LAR": "LA", "WSH": "WAS", "LVR": "LV", "ARZ": "ARI"}


def gid_map():
    g = pd.read_csv(RP / "games.csv"); g = g[g.season >= 2025]
    d = {}
    for _, r in g.iterrows():
        d[(r.gameday, r.away_team + r.home_team)] = r.game_id
    return d


def event_gid(ev, GM):
    e = ev.split("-")[1]; date = dt.date(2000 + int(e[:2]), MON[e[2:5]], int(e[5:7])); teams = e[7:]
    for a, b in NORM.items():
        teams = teams.replace(a, b)
    for dd in (0, -1, 1):
        x = GM.get(((date + dt.timedelta(days=dd)).isoformat(), teams))
        if x:
            return x
    return None


def pos_map():
    S = pd.concat([pd.read_csv(RP / "sp" / f"w_{y}.csv", usecols=["player_display_name", "position", "team", "season", "week", "carries", "targets"], low_memory=False) for y in (2025, 2026)])
    S = S[S.player_display_name.notna()].copy(); S["k"] = S.player_display_name.astype(str).map(kb.key)
    pm = S.groupby("k").position.agg(lambda s: s.mode().iloc[0]).to_dict()
    return pm, S


def valid(r):
    b, a = kb.f(r[1]), kb.f(r[2])
    return b is not None and a is not None and 0 < b < a < 1 and a - b <= 0.08


def quote(c, lo, hi, daily=False):
    rows = [r for r in (c.get("h") or []) + ((c.get("d") or []) if daily else []) if r[0] and lo <= r[0] <= hi and valid(r)]
    if not rows:
        return None
    r = max(rows, key=lambda r: r[0]); return kb.f(r[1]), kb.f(r[2])


def fee(c):
    n = max(1, round(25 / max(c, 0.01)))
    return math.ceil(7 * n * c * (1 - c) - 1e-9) / 100 / n


def main():
    M = json.load(gzip.open(ROOT / "data/kalshi_hist/markets.json.gz", "rt")); C = json.load(gzip.open(ROOT / "data/kalshi_hist/candles.json.gz", "rt"))
    GM = gid_map(); PM, _ = pos_map()
    W = pd.read_csv(HERE / "wx_games.csv"); W = pd.concat([W, labels(W)], axis=1).set_index("game_id")
    FC = json.loads((HERE / "fc_games.json").read_text())
    groups = collections.defaultdict(list)
    for t, m in M.items():
        st = SER.get(m["series"])
        if not st or t not in C or m.get("result") not in ("yes", "no", "scalar"):
            continue
        gid = event_gid(m["event_ticker"], GM)
        if not gid or gid not in W.index:      # W only has outdoor stadium games
            continue
        pkey = t.rsplit("-", 1)[0] if st != "td" else t
        groups[(st, gid, pkey)].append(t)
    rows = []
    for (st, gid, pkey), ts in groups.items():
        m0 = M[ts[0]]; kick = kb.kickoff(m0)
        name = (m0.get("yes_sub_title") or m0.get("title") or "").split(":")[0]
        pos = PM.get(kb.key(name), "?")
        w = W.loc[gid]; f = FC.get(gid) or {}
        for when, lo, hi, daily in (("kick", kick - 3 * 3600, kick, False), ("h3_24", kick - 24 * 3600, kick - 3 * 3600, False), ("d1_2", kick - 48 * 3600, kick - 24 * 3600, True)):
            qs = []
            for t in ts:
                q = quote(C[t], lo, hi, daily)
                if q:
                    m = M[t]; y = 1.0 if m["result"] == "yes" else 0.0 if m["result"] == "no" else float(m.get("settlement_value_dollars") or 0.5)
                    qs.append((t, m.get("floor_strike"), q[0], q[1], y))
            if not qs:
                continue
            fd = f.get("2" if when == "d1_2" else "1") or {}
            for side in ("under", "over"):
                for tgt in (0.5, 0.6):
                    cand = [(abs(((1 - b) if side == "under" else a) - tgt), t, k, b, a, y) for t, k, b, a, y in qs]
                    _, t, k, b, a, y = min(cand)
                    c = (1 - b) if side == "under" else a
                    if st != "td" and abs(c - tgt) > 0.10:
                        continue
                    pay = (1 - y) if side == "under" else y
                    rows.append({"st": st, "pos": pos, "gid": gid, "season": int(gid[:4]), "week": int(gid[5:7]), "player": name, "when": when, "side": side, "tgt": tgt,
                                 "strike": k, "c": round(c, 3), "fee": round(fee(c), 4), "pay": pay,
                                 **{g: bool(w[g]) for g in ["normal", "light_rain", "rain", "heavy_rain", "rain_wind10", "wind15any", "snow"]},
                                 "f_pp": fd.get("pp"), "f_pr": fd.get("precip"), "f_w": fd.get("wind"), "f_sn": fd.get("snow"), "f_t": fd.get("temp")})
    B = pd.DataFrame(rows)
    fsnow = (B.f_sn.fillna(0) > 0.3) | (B.f_t.fillna(60) <= 33)
    B["f_rain"] = ((B.f_pp.fillna(0) >= 60) | (B.f_pr.fillna(0) >= 2)) & ~fsnow
    B["f_rainwind"] = B.f_rain & (B.f_w.fillna(0) >= 10)
    B["f_wind15"] = (B.f_w.fillna(0) >= 15) & ~B.f_rain & ~fsnow
    B["f_bad"] = ((B.f_pp.fillna(0) >= 40) | (B.f_w.fillna(0) >= 15)) & ~fsnow      # the wx_props paper rule (rain 40%+ or wind 15+)
    B["f_normal"] = (B.f_pp.fillna(100) < 30) & (B.f_w.fillna(99) < 10) & ~fsnow
    B["half"] = np.where(B.season == 2025, np.where(B.week <= 9, "25a", "25b"), np.where(B.week <= 9, "26a", "26b"))
    B.to_csv(HERE / "bets.csv.gz", index=False)
    print(len(B), "bet rows")


if __name__ == "__main__":
    main()
