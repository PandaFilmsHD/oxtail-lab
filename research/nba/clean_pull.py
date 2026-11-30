"""Clean NBA Kalshi price pull: EVERY strike that opened before tip (no volume-based picking, which leaked the outcome).

1. hourly candles, 8h before tip -> tip, for points / rebounds / assists / threes props + game lines  -> clean_hourly.json.gz
2. 1-minute candles, 4h before tip -> 20 min after, for every pregame POINTS strike in games with a late scratch -> clean_scratch.json.gz
Format: {ticker: {"gid", "tip", "h" or "m": [[end_ts, bid, ask], ...]}}. Resumable.
"""
import collections, datetime as dt, gzip, json, os, sys, time
from k import get
from mapg import game_of

P = json.load(gzip.open("cur_props.json.gz", "rt"))
L = json.load(gzip.open("lines_markets.json.gz", "rt"))
SER = {"KXNBAPTS", "KXNBAREB", "KXNBAAST", "KXNBA3PT"}
ts = lambda s: int(dt.datetime.fromisoformat(s.replace("Z", "+00:00")).timestamp())
row = lambda c: [c.get("end_period_ts"), (c.get("yes_bid") or {}).get("close_dollars"), (c.get("yes_ask") or {}).get("close_dollars")]
budget = float(sys.argv[1]) if len(sys.argv) > 1 else 1e9
t0 = time.time()

byg = collections.defaultdict(list); tip_of = {}; scr = set()
for t, m in list(P.items()) + [(t, m) for t, m in L.items() if m.get("src") == "/markets"]:
    if t in P and m["series"] not in SER:
        continue
    g = game_of(m["event_ticker"])
    if not g:
        continue
    tip = ts(g["date"])
    if not m.get("open_time") or ts(m["open_time"]) >= tip:
        continue
    byg[g["id"]].append(t); tip_of[g["id"]] = tip
    if t in P and m["series"] == "KXNBAPTS" and m["result"] == "scalar":
        scr.add(g["id"])
print(f"{len(byg)} games, {sum(len(v) for v in byg.values())} pregame markets, {len(scr)} scratch games", flush=True)


def load(p):
    return json.load(gzip.open(p, "rt")) if os.path.exists(p) else {}


def save(C, p):
    json.dump(C, gzip.open(p, "wt"), separators=(",", ":"))


def batch(tickers, start, end, per, key, C, gid):
    """Batch endpoint (up to 100 per call); falls back to one by one if it fails."""
    try:
        j = get("/markets/candlesticks", {"market_tickers": ",".join(tickers), "start_ts": start, "end_ts": end, "period_interval": per})
        got = set()
        for mk in j.get("markets") or []:
            t = mk.get("market_ticker") or mk.get("ticker")
            if t in tickers:
                C[t] = {"gid": gid, "tip": tip_of[gid], key: [row(c) for c in mk.get("candlesticks") or []]}; got.add(t)
        for t in tickers:
            C.setdefault(t, {"gid": gid, "tip": tip_of[gid], key: []})
        return
    except Exception as e:
        print("batch failed, one by one:", str(e)[:80], flush=True)
    for t in tickers:
        m = P.get(t) or L.get(t)
        try:
            r = get(f"/series/{m['series']}/markets/{t}/candlesticks", {"start_ts": start, "end_ts": end, "period_interval": per})
            C[t] = {"gid": gid, "tip": tip_of[gid], key: [row(c) for c in r.get("candlesticks") or []]}
        except Exception as e:
            C[t] = {"gid": gid, "tip": tip_of[gid], "err": str(e)[:80]}
        time.sleep(0.3)


# 1) 1-minute around tip for scratch games' points strikes (the late-scratch test), first
S = load("clean_scratch.json.gz"); n = 0
for gid in sorted(scr):
    if time.time() - t0 > budget:
        break
    tk = [t for t in byg[gid] if t in P and P[t]["series"] == "KXNBAPTS" and t not in S]
    tip = tip_of[gid]
    for i in range(0, len(tk), 8):
        batch(tk[i:i + 8], tip - 4 * 3600 - 300, tip + 1200, 1, "m", S, gid); time.sleep(0.4)
    n += 1
    if n % 10 == 0:
        save(S, "clean_scratch.json.gz"); print(f"scratch games {n}/{len(scr)}  {int(time.time() - t0)}s", flush=True)
save(S, "clean_scratch.json.gz")
print(f"scratch done: {len(S)} markets", flush=True)

# 2) hourly for everything
H = load("clean_hourly.json.gz"); n = 0
for gid in sorted(byg, key=lambda g: tip_of[g]):
    if time.time() - t0 > budget:
        break
    tk = [t for t in byg[gid] if t not in H]
    tip = tip_of[gid]
    for i in range(0, len(tk), 100):
        batch(tk[i:i + 100], tip - 8 * 3600, tip, 60, "h", H, gid); time.sleep(0.4)
    n += 1
    if n % 25 == 0:
        save(H, "clean_hourly.json.gz"); print(f"hourly games {n}/{len(byg)}  {len(H)} markets  {int(time.time() - t0)}s", flush=True)
save(H, "clean_hourly.json.gz")
print(f"hourly done: {len(H)} markets, {sum(1 for v in H.values() if v.get('h'))} with candles", flush=True)
