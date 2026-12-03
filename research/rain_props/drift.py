"""Do QB prop UNDER prices drift (get pricier or cheaper) as kickoff nears in rain games? Kalshi 2025-26.
Fix the rung chosen 3-24h out (pass yds: under nearest 50c; pass TDs: under nearest 60c), then read that SAME ticker's
under price (1 - yes bid, real two-sided quotes) at 48-72h, 24-48h, 3-24h and the last 3h. Rain = day-1 forecast rain 60%+ or 2mm+.
python3 -I drift.py"""
import collections, gzip, json, sys, pathlib, numpy as np
HERE = pathlib.Path(__file__).parent; ROOT = HERE.parents[1]
sys.path.insert(0, str(ROOT / "scripts")); sys.path.insert(0, str(HERE))
import kalshi_backtest as kb
from market_test import gid_map, event_gid, quote, pos_map
M = json.load(gzip.open(ROOT / "data/kalshi_hist/markets.json.gz", "rt")); C = json.load(gzip.open(ROOT / "data/kalshi_hist/candles.json.gz", "rt"))
GM = gid_map(); FC = json.loads((HERE / "fc_games.json").read_text()); PM, _ = pos_map()
import pandas as pd
W = pd.read_csv(HERE / "wx_games.csv").set_index("game_id")
groups = collections.defaultdict(list)
for t, m in M.items():
    st = {"KXNFLPASSYDS": "pass_yds", "KXNFLPASSTDS": "pass_tds"}.get(m["series"])
    if not st or t not in C or m.get("result") not in ("yes", "no", "scalar"): continue
    gid = event_gid(m["event_ticker"], GM)
    if gid and gid in W.index: groups[(st, gid, t.rsplit("-", 1)[0])].append(t)
WIN = {"d2 (48-72h)": (72, 48, True), "d1 (24-48h)": (48, 24, True), "h3_24": (24, 3, False), "kick (0-3h)": (3, 0, False)}
res = collections.defaultdict(lambda: collections.defaultdict(list))
for (st, gid, pk), ts in groups.items():
    kick = kb.kickoff(M[ts[0]]); f = (FC.get(gid) or {}).get("1") or {}
    if (f.get("snow") or 0) > 0.3 or (f.get("temp") or 60) <= 33: continue
    grp = "rain" if (f.get("pp") or 0) >= 60 or (f.get("precip") or 0) >= 2 else "normal" if (f.get("pp") or 100) < 30 and (f.get("wind") or 99) < 10 else None
    if not grp: continue
    tgt = 0.5 if st == "pass_yds" else 0.6
    qs = [(t, quote(C[t], kick - 24 * 3600, kick - 3 * 3600)) for t in ts]
    qs = [(t, q) for t, q in qs if q]
    if not qs: continue
    t, q = min(qs, key=lambda x: abs((1 - x[1][0]) - tgt))
    if abs((1 - q[0]) - tgt) > 0.10: continue
    m = M[t]; y = 1.0 if m["result"] == "yes" else 0.0 if m["result"] == "no" else float(m.get("settlement_value_dollars") or .5)
    row = {}
    for w, (a, b, d) in WIN.items():
        qq = quote(C[t], kick - a * 3600, kick - b * 3600, d)
        if qq: row[w] = 1 - qq[0]
    row["settled under"] = 1 - y
    res[(st, grp)]["rows"].append(row)
for (st, grp), d in sorted(res.items()):
    R = d["rows"]; print(f"\n{st} {grp}: {len(R)} player-games")
    ref = "kick (0-3h)"
    for w in WIN:
        pairs = [(r[w], r[ref]) for r in R if w in r and ref in r]
        if pairs and w != ref:
            diff = np.array([b - a for a, b in pairs]) * 100
            print(f"  under price {w} -> last 3h: {diff.mean():+.1f}c (median {np.median(diff):+.1f}, n={len(diff)}, rose in {100*np.mean(diff>0):.0f}%)")
    for w in WIN:
        v = [r[w] for r in R if w in r]
        if v: print(f"  avg under price at {w}: {100*np.mean(v):.1f}c (n={len(v)})")
    print(f"  under actually won: {100*np.mean([r['settled under'] for r in R]):.0f}%")
