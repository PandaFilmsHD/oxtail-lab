import gzip, json, sys, math, collections, datetime as dt, time, os, requests
sys.path.insert(0, '/home/claude/oxtail-lab/scripts')
import kalshi_backtest as kb
from props_lab import LOC, ROOF
M = json.load(gzip.open('/home/claude/oxtail-lab/data/kalshi_hist/markets.json.gz', 'rt'))
C = json.load(gzip.open('/home/claude/oxtail-lab/data/kalshi_hist/candles.json.gz', 'rt'))
FIXR = {v: k for k, v in kb.FIX.items()}
ev = collections.defaultdict(list)
for t, m in M.items():
    if m['series'] == 'KXNFLTOTAL' and t in C and m.get('result') in ('yes', 'no') and m.get('floor_strike') is not None:
        ev[m['event_ticker']].append(t)
CACHE = '/tmp/wx96/fc.json'; FC = json.load(open(CACHE)) if os.path.exists(CACHE) else {}
def home_of(e):
    teams = e.split('-')[1][7:]
    for a, b in kb.FIX.items(): teams = teams.replace(a, b)
    for n in (2, 3):
        if teams[-n:] in LOC: return teams[-n:]
    return None
def fc(team, kick):
    k = f"{team}|{int(kick)}"
    if k in FC: return FC[k]
    lat, lon = LOC[team]; t = dt.datetime.fromtimestamp(kick, dt.timezone.utc)
    hv = []
    for d in range(1, 7):
        hv += [f"wind_speed_10m_previous_day{d}", f"precipitation_probability_previous_day{d}", f"snowfall_previous_day{d}", f"temperature_2m_previous_day{d}", f"rain_previous_day{d}"]
    for i in range(4):
        try:
            r = requests.get("https://previous-runs-api.open-meteo.com/v1/forecast", params={"latitude": lat, "longitude": lon, "hourly": ",".join(hv), "wind_speed_unit": "mph", "temperature_unit": "fahrenheit",
                             "timezone": "UTC", "start_date": t.date().isoformat(), "end_date": t.date().isoformat()}, timeout=30).json()
            h = r["hourly"]; j = min(range(len(h["time"])), key=lambda j: abs(dt.datetime.fromisoformat(h["time"][j] + "+00:00") - t))
            out = {}
            for d in range(1, 7):
                g = lambda v: h.get(f"{v}_previous_day{d}", [None] * 99)[j]
                w, pp, sn, tp, rn = g("wind_speed_10m"), g("precipitation_probability"), g("snowfall"), g("temperature_2m"), g("rain")
                if w is None: out[d] = None; continue
                snow = (sn or 0) > 0 or (tp is not None and tp <= 32 and (pp or 0) >= 40 and not (rn or 0))
                out[d] = {"wind": w, "rain": pp, "snow": snow}
            FC[k] = out; return out
        except Exception as ex:
            time.sleep(3 * (i + 1))
    FC[k] = None; return None
def q(row, which):  # (bid, ask) at or before ts from daily (or hourly if close)
    c = C[row]; best = None
    for r in (c.get('h') or []) + (c.get('d') or []):
        if r[0] <= which and kb.f(r[1]) and kb.f(r[2]) and 0 < kb.f(r[1]) < kb.f(r[2]) < 1:
            if best is None or r[0] > best[0]: best = r
    if not best or which - best[0] > 30 * 3600: return None
    b, a = kb.f(best[1]), kb.f(best[2])
    return (b, a) if a - b <= 0.10 else None
from concurrent.futures import ThreadPoolExecutor
jobs=[]
for e, ts_ in ev.items():
    h = home_of(e)
    if h and h not in ROOF: jobs.append((h, kb.kickoff(M[ts_[0]])))
with ThreadPoolExecutor(8) as ex: list(ex.map(lambda a: fc(*a), jobs))
json.dump(FC, open(CACHE, 'w')); print('forecasts', len(FC), 'none', sum(v is None for v in FC.values()), flush=True)
res = collections.defaultdict(list); base = collections.defaultdict(list); keep = collections.defaultdict(list)
for e, ts_ in ev.items():
    h = home_of(e)
    if not h or h in ROOF: continue
    kick = kb.kickoff(M[ts_[0]])
    F = fc(h, kick)
    if not F: continue
    for L in (24, 48, 72, 96, 120, 144):
        d = L // 24; w = F.get(str(d)) or F.get(d)
        if not w or w["wind"] is None: continue
        qual = not w["snow"] and (w["wind"] >= 10 or (w["rain"] or 0) >= 40)
        w1 = F.get("1") or F.get(1)
        if qual and w1: keep[L].append(not w1["snow"] and (w1["wind"] >= 10 or (w1["rain"] or 0) >= 40))
        tag = res if qual else base
        when = kick - L * 3600
        quotes = {t: q(t, when) for t in ts_}
        quotes = {t: v for t, v in quotes.items() if v}
        if len(quotes) < 2: continue
        # total = strike whose yes mid is closest to 0.5
        tl = min(quotes, key=lambda t: abs(sum(quotes[t]) / 2 - 0.5)); line = M[tl]['floor_strike']
        tgt = min(quotes, key=lambda t: abs(M[t]['floor_strike'] - (line + 3)))
        if abs(M[tgt]['floor_strike'] - (line + 3)) > 1.5: continue
        bid, ask = quotes[tgt]; c = 1 - bid
        if not (0.4 <= c <= 0.75): continue
        n = max(1, round(25 / c)); cost = c + math.ceil(7 * n * c * (1 - c) - 1e-9) / 100 / n
        win = M[tgt]['result'] == 'no'
        tag[L].append({"e": e, "c": round(c, 3), "pnl": (1 if win else 0) - cost, "cost": cost, "win": win, "wind": w["wind"], "rain": w["rain"]})
json.dump(FC, open(CACHE, 'w'))
summary = {}
for L in sorted(base):
    R = base[L]; st = sum(x['cost'] for x in R); print('NOQUAL', L, len(R), round(100*sum(x['pnl'] for x in R)/st,1))
for L in sorted(keep): print('still qualifies at T-24 from', L, round(100*sum(keep[L])/len(keep[L])), '% of', len(keep[L]))
for L in sorted(res):
    R = res[L]; st = sum(x['cost'] for x in R); pnl = sum(x['pnl'] for x in R)
    summary[L] = {"n": len(R), "hit": round(100 * sum(x['win'] for x in R) / len(R), 1), "roi": round(100 * pnl / st, 1), "avg_price": round(sum(x['c'] for x in R) / len(R), 3)}
    print(L, summary[L])
json.dump({"summary": summary, "rows": res}, open('/tmp/wx96/out.json', 'w'))
