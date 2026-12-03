"""Kalshi 2025-26 receiving-market quote table for outdoor games (all rungs, three timings), tagged with receiver role + forecasts.
Reuses research/rain_props/market_test.py helpers (real two-sided quotes: bid>0, spread<=8c; timing windows kick / h3_24 / d1_2).
Role (pre-game): rank among the team's WRs (or TEs) by season-to-date targets/game (from _rows.parquet, built by hist.py), aDOT, rookie.
  python -I research/wx_rec/mk.py -> quotes.parquet (one row per player x market x game x timing x rung)
"""
import collections, gzip, json, pathlib, sys
import numpy as np, pandas as pd
HERE = pathlib.Path(__file__).parent; ROOT = HERE.parents[1]
sys.path.insert(0, str(ROOT / "scripts")); sys.path.insert(0, str(ROOT / "research/rain_props"))
import kalshi_backtest as kb
import market_test as mt
from hist_effects import labels
SER = {"KXNFLRECYDS": "rec_yds", "KXNFLREC": "rec", "KXNFLANYTD": "td"}


def roles():
    R = pd.read_parquet(HERE / "_rows.parquet")
    R = R[R.season >= 2025].copy()
    R["k"] = R.name.astype(str).map(kb.key)
    return R.set_index(["game_id", "k"])[["position", "rk", "e_tgt", "e_yds", "e_rec", "adot", "rookie", "fav", "team", "e_td"]]


def main():
    M = json.load(gzip.open(ROOT / "data/kalshi_hist/markets.json.gz", "rt")); C = json.load(gzip.open(ROOT / "data/kalshi_hist/candles.json.gz", "rt"))
    GM = mt.gid_map(); PM, _ = mt.pos_map(); RL = roles()
    W = pd.read_csv(ROOT / "research/rain_props/wx_games.csv"); W = pd.concat([W, labels(W)], axis=1).set_index("game_id")
    FC = json.loads((ROOT / "research/rain_props/fc_games.json").read_text())
    groups = collections.defaultdict(list)
    for t, m in M.items():
        st = SER.get(m["series"])
        if not st or t not in C or m.get("result") not in ("yes", "no", "scalar"):
            continue
        gid = mt.event_gid(m["event_ticker"], GM)
        if not gid or gid not in W.index:
            continue
        pkey = t.rsplit("-", 1)[0] if st != "td" else t
        groups[(st, gid, pkey)].append(t)
    rows = []
    for (st, gid, pkey), ts in groups.items():
        m0 = M[ts[0]]; kick = kb.kickoff(m0)
        name = (m0.get("yes_sub_title") or m0.get("title") or "").split(":")[0].strip()
        k = kb.key(name)
        try:
            rl = RL.loc[(gid, k)]
            rl = rl.iloc[0] if isinstance(rl, pd.DataFrame) else rl
            rl = rl.to_dict()
        except KeyError:
            rl = {"position": PM.get(k, "?")}
        w = W.loc[gid]; f = FC.get(gid) or {}
        for when, lo, hi, daily in (("kick", kick - 3 * 3600, kick, False), ("h3_24", kick - 24 * 3600, kick - 3 * 3600, False), ("d1_2", kick - 48 * 3600, kick - 24 * 3600, True)):
            fd = f.get("2" if when == "d1_2" else "1") or {}
            for t in ts:
                q = mt.quote(C[t], lo, hi, daily)
                if not q:
                    continue
                m = M[t]; y = 1.0 if m["result"] == "yes" else 0.0 if m["result"] == "no" else float(m.get("settlement_value_dollars") or 0.5)
                rows.append({"st": st, "gid": gid, "pkey": pkey, "player": name, "when": when, "strike": m.get("floor_strike"), "bid": q[0], "ask": q[1], "y": y,
                             "season": int(gid[:4]), "week": int(gid[5:7]),
                             **{g: bool(w[g]) for g in ["normal", "light_rain", "rain", "heavy_rain", "rain_wind10", "wind15any", "snow"]},
                             "f_pp": fd.get("pp"), "f_pr": fd.get("precip"), "f_w": fd.get("wind"), "f_sn": fd.get("snow"), "f_t": fd.get("temp"),
                             **{"r_" + a: b for a, b in rl.items()}})
    Q = pd.DataFrame(rows)
    Q.to_parquet(HERE / "quotes.parquet", index=False)
    print(len(Q), Q.groupby(["st", "r_position"]).pkey.nunique())


if __name__ == "__main__":
    main()
