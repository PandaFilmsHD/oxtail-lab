"""Kalshi NFL price history, for backtesting Prop Lab's Kalshi picks against what the prices really were before kickoff.

All public, no key: settled markets come from /markets (recent) and /historical/markets (archived),
price history from candlesticks (/series/{s}/markets/{t}/candlesticks, or /historical/markets/{t}/candlesticks once archived).

  python scripts/kalshi_history.py --inventory        how many settled NFL markets exist, by series and month
  python scripts/kalshi_history.py --markets          save every settled NFL market (ticker, strike, result, times)  -> data/kalshi_hist/markets.json.gz
  python scripts/kalshi_history.py --candles [N]      daily candles for each market's whole life + hourly for its last 36h (resumable, N per run)
"""
import collections, gzip, json, pathlib, sys, time
import requests

ROOT = pathlib.Path(__file__).resolve().parents[1]
import os
SPORT = (os.getenv("SPORT") or "nfl").lower()          # nfl | cfb | nba
OUT = ROOT / "data" / ("kalshi_hist" if SPORT == "nfl" else f"kalshi_hist_{SPORT}")
API = "https://api.elections.kalshi.com/trade-api/v2"
SERIES = ["KXNFLGAME", "KXNFLSPREAD", "KXNFLTOTAL", "KXNFLPASSYDS", "KXNFLRSHYDS", "KXNFLRECYDS", "KXNFLREC", "KXNFLPASSTDS", "KXNFLANYTD"]
PREFIX = {"cfb": ("KXNCAAF",), "nba": ("KXNBA",)}
GAME_LEVEL = lambda ser: any(x in ser for x in ("GAME", "SPREAD", "TOTAL"))
KEEP = ("ticker", "event_ticker", "title", "yes_sub_title", "subtitle", "floor_strike", "cap_strike", "strike_type", "result", "status",
        "open_time", "close_time", "expected_expiration_time", "expiration_time", "settlement_value_dollars", "volume", "volume_fp",
        "last_price_dollars", "custom_strike")


def get(path, params=None, tries=5):
    for i in range(tries):
        r = requests.get(API + path, params=params, timeout=40)
        if r.status_code == 429:
            time.sleep(2 + 3 * i); continue
        if r.status_code >= 500:
            time.sleep(2 + 2 * i); continue
        r.raise_for_status()
        return r.json()
    r.raise_for_status()


def pages(path, params, key="markets"):
    cur = None
    while True:
        j = get(path, dict(params, limit=1000, **({"cursor": cur} if cur else {})))
        yield from j.get(key) or []
        cur = j.get("cursor")
        if not cur:
            break


def discover():
    """Series tickers for this sport (NFL is fixed; others found by ticker prefix)."""
    if SPORT == "nfl":
        return SERIES
    found = set()
    for params in ({"category": "Sports"}, {}):
        try:
            for x in get("/series", params).get("series") or []:
                t = x.get("ticker") or ""
                if t.startswith(PREFIX[SPORT]):
                    found.add(t); print("  series", t, "|", x.get("title"), flush=True)
        except Exception as e:
            print("series list:", e)
        if found:
            break
    ser = sorted(found)
    if SPORT == "cfb":   # only game lines (the weather-under test), not props
        ser = [t for t in ser if GAME_LEVEL(t)]
    return ser


def all_settled():
    seen = {}
    for ser in discover():
        n0 = len(seen)
        for path, extra in (("/markets", {"status": "settled"}), ("/historical/markets", {})):
            try:
                for m in pages(path, {"series_ticker": ser, **extra}):
                    seen.setdefault(m["ticker"], {k: m.get(k) for k in KEEP if m.get(k) is not None} | {"series": ser, "src": path})
            except Exception as e:
                print(f"  {ser} {path}: {e}")
        print(f"{ser}: {len(seen) - n0} settled markets", flush=True)
    return seen


def inventory():
    try:
        print("cutoff:", get("/historical/cutoff"))
    except Exception as e:
        print("cutoff:", e)
    M = all_settled()
    by = collections.Counter((m["series"], (m.get("close_time") or "")[:7]) for m in M.values())
    for (s, mo), n in sorted(by.items()):
        print(f"  {s:14s} {mo}  {n}")
    print("total", len(M))
    return M


def save_markets(M):
    OUT.mkdir(parents=True, exist_ok=True)
    with gzip.open(OUT / "markets.json.gz", "wt") as f:
        json.dump(M, f, separators=(",", ":"))
    print(f"saved {len(M)} markets")


def _rows(cs):
    out = []
    for c in cs or []:
        yb, ya, pr = c.get("yes_bid") or {}, c.get("yes_ask") or {}, c.get("price") or {}
        pick = lambda d: d.get("close_dollars") or d.get("close")
        out.append([c.get("end_period_ts"), pick(yb), pick(ya), pick(pr), c.get("volume_fp") or c.get("volume")])
    return out


def candles(limit):
    """per market: daily candles over its whole life (so the opening price is there) + hourly candles for the last 36h before close.
    Recent markets go 100 at a time through the batch endpoint; archived ones one by one through /historical."""
    import datetime as dt
    M = json.load(gzip.open(OUT / "markets.json.gz", "rt"))
    cpath = OUT / "candles.json.gz"
    C = json.load(gzip.open(cpath, "rt")) if cpath.exists() else {}
    vol = lambda m: float(m.get("volume_fp") or m.get("volume") or 0)
    rest = [t for t in M if t not in C]
    # recent markets first (fast, 100 per request), then archived ones by volume, biggest first
    # recent ones grouped by close time (each batch call shares one time window, so keep same-day markets together)
    rest.sort(key=lambda t: (M[t].get("src") != "/markets", M[t]["close_time"] if M[t].get("src") == "/markets" else -vol(M[t])))
    todo = rest[:limit]
    print(f"candles: {len(C)} done, {len(todo)} this run, {len(M) - len(C) - len(todo)} left after", flush=True)
    ts = lambda s_: int(dt.datetime.fromisoformat(s_.replace("Z", "+00:00")).timestamp())
    t0 = time.time()
    live = [t for t in todo if M[t].get("src") == "/markets"]
    arch = [t for t in todo if M[t].get("src") != "/markets"]
    for i in range(0, len(live), 100):
        grp = live[i:i + 100]
        o = min(ts(M[t].get("open_time") or M[t]["close_time"]) for t in grp); e = max(ts(M[t]["close_time"]) for t in grp)
        e0 = min(ts(M[t]["close_time"]) for t in grp)
        got = {t: {"d": [], "h": []} for t in grp}
        for per, start in ((1440, o), (60, e0 - 36 * 3600)):
            try:
                j = get("/markets/candlesticks", {"market_tickers": ",".join(grp), "start_ts": start, "end_ts": e, "period_interval": per})
                for mk in j.get("markets") or []:
                    t = mk.get("market_ticker") or mk.get("ticker")
                    if t in got:
                        rows = _rows(mk.get("candlesticks"))
                        if per == 60:   # keep only each market's own last 36h
                            ce = ts(M[t]["close_time"]); rows = [r for r in rows if r[0] and r[0] >= ce - 36 * 3600]
                        got[t]["d" if per == 1440 else "h"] = rows
            except Exception as ex:
                for t in grp:
                    got[t]["err"] = str(ex)[:120]
        C.update(got)
        if (i // 100) % 20 == 19:
            json.dump(C, gzip.open(cpath, "wt"), separators=(",", ":")); print(f"  batch {i + 100}/{len(live)}  {time.time() - t0:.0f}s", flush=True)
    from concurrent.futures import ThreadPoolExecutor

    def one(t):
        m = M[t]; e = ts(m["close_time"]); o = ts(m.get("open_time") or m["close_time"])
        if vol(m) < 200:            # barely traded: no real price to backtest against
            return t, {"skip": "volume under 200"}
        rec = {}
        # player props open on game day, so the 36h hourly window already includes their opening price: skip the daily call
        pers = ((60, e - 36 * 3600),) if not GAME_LEVEL(m["series"]) else ((1440, o), (60, e - 36 * 3600))
        for per, start in pers:
            try:
                j = get(f"/historical/markets/{t}/candlesticks", {"start_ts": start, "end_ts": e, "period_interval": per})
                rec["d" if per == 1440 else "h"] = _rows(j.get("candlesticks"))
            except Exception as ex:
                rec["err"] = str(ex)[:120]
        return t, rec

    with ThreadPoolExecutor(max_workers=4) as ex:        # Kalshi's public limit answers 429 above ~4 requests/s
        for i, (t, rec) in enumerate(ex.map(one, arch)):
            C[t] = rec
            if i % 1000 == 999:
                json.dump(C, gzip.open(cpath, "wt"), separators=(",", ":")); print(f"  archived {i + 1}/{len(arch)}  {time.time() - t0:.0f}s", flush=True)
    json.dump(C, gzip.open(cpath, "wt"), separators=(",", ":"))
    bad = sum(1 for v in C.values() if v.get("err"))
    print(f"candles saved: {len(C)} markets, {bad} with errors, {time.time() - t0:.0f}s")
    ex = next((v for v in C.values() if v.get("h")), None)
    print("example:", json.dumps(ex)[:400] if ex else None)


if __name__ == "__main__":
    if "--inventory" in sys.argv:
        inventory()
    elif "--markets" in sys.argv:
        save_markets(all_settled())
    elif "--candles" in sys.argv:
        i = sys.argv.index("--candles")
        candles(int(sys.argv[i + 1]) if len(sys.argv) > i + 1 and sys.argv[i + 1].isdigit() else 3000)
