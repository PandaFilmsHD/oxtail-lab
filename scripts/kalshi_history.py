"""Kalshi NFL price history, for backtesting Prop Lab's Kalshi picks against what the prices really were before kickoff.

All public, no key: settled markets come from /markets (recent) and /historical/markets (archived),
price history from candlesticks (/series/{s}/markets/{t}/candlesticks, or /historical/markets/{t}/candlesticks once archived).

  python scripts/kalshi_history.py --inventory        how many settled NFL markets exist, by series and month
  python scripts/kalshi_history.py --markets          save every settled NFL market (ticker, strike, result, times)  -> data/kalshi_hist/markets.json.gz
  python scripts/kalshi_history.py --candles [N]      hourly candles for the last 72h before each market closed (resumable, N markets per run)
"""
import collections, gzip, json, pathlib, sys, time
import requests

ROOT = pathlib.Path(__file__).resolve().parents[1]
OUT = ROOT / "data" / "kalshi_hist"
API = "https://api.elections.kalshi.com/trade-api/v2"
SERIES = ["KXNFLGAME", "KXNFLSPREAD", "KXNFLTOTAL", "KXNFLPASSYDS", "KXNFLRSHYDS", "KXNFLRECYDS", "KXNFLREC", "KXNFLPASSTDS", "KXNFLANYTD"]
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


def all_settled():
    seen = {}
    for ser in SERIES:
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


def candles(limit):
    import datetime as dt
    M = json.load(gzip.open(OUT / "markets.json.gz", "rt"))
    cpath = OUT / "candles.json.gz"
    C = json.load(gzip.open(cpath, "rt")) if cpath.exists() else {}
    todo = [t for t in M if t not in C][:limit]
    print(f"candles: {len(C)} done, {len(todo)} this run, {len(M) - len(C) - len(todo)} left after")
    t0 = time.time()
    for i, t in enumerate(todo):
        m = M[t]
        end = int(dt.datetime.fromisoformat(m["close_time"].replace("Z", "+00:00")).timestamp())
        start = end - 72 * 3600
        q = {"start_ts": start, "end_ts": end, "period_interval": 60}
        try:
            try:
                j = get(f"/series/{m['series']}/markets/{t}/candlesticks", q, tries=2)
            except Exception:
                j = get(f"/historical/markets/{t}/candlesticks", q)
            rows = []
            for c in j.get("candlesticks") or []:
                yb, ya, pr = c.get("yes_bid") or {}, c.get("yes_ask") or {}, c.get("price") or {}
                pick = lambda d: d.get("close_dollars") or d.get("close")
                rows.append([c.get("end_period_ts"), pick(yb), pick(ya), pick(pr), c.get("volume_fp") or c.get("volume")])
            C[t] = rows
        except Exception as e:
            C[t] = {"err": str(e)[:120]}
        if i % 200 == 199:
            json.dump(C, gzip.open(cpath, "wt"), separators=(",", ":"))
            print(f"  {i + 1}/{len(todo)}  {time.time() - t0:.0f}s", flush=True)
    json.dump(C, gzip.open(cpath, "wt"), separators=(",", ":"))
    bad = sum(1 for v in C.values() if isinstance(v, dict))
    print(f"candles saved: {len(C)} markets, {bad} errors")
    ex = next((v for v in C.values() if isinstance(v, list) and v), None)
    print("example rows:", ex[-3:] if ex else None)


if __name__ == "__main__":
    if "--inventory" in sys.argv:
        inventory()
    elif "--markets" in sys.argv:
        save_markets(all_settled())
    elif "--candles" in sys.argv:
        i = sys.argv.index("--candles")
        candles(int(sys.argv[i + 1]) if len(sys.argv) > i + 1 and sys.argv[i + 1].isdigit() else 3000)
