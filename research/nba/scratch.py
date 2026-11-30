"""NBA late-scratch test + game-line calibration, on the Kalshi candles pulled by research_nba.yml.

Run from research/nba:  python scratch.py
Needs lean_candles.json.gz (1-minute candles around tip), hourly.json.gz (game lines), cur_props.json.gz,
lines_markets.json.gz, box.json.gz, espn_games.json.

Late scratch: a listed player whose points market settled "scalar" (active but never played -> settles at the last fair
price). His market stops quoting when the news hits, so news time = last minute his ladder had a real quote.
Bet: teammates' points overs (YES) at the first real quote 1 / 5 / 15 minutes after the news, before tip.
Controls: the same teammates bought 20 minutes BEFORE the news, and the opponents' players after the news.
"""
import bisect, collections, gzip, json, math, random

f = lambda x: float(x) if x not in (None, "") else None
P = json.load(gzip.open("cur_props.json.gz", "rt"))
L = json.load(gzip.open("lines_markets.json.gz", "rt"))
LC = json.load(gzip.open("lean_candles.json.gz", "rt"))
try:
    HC = json.load(gzip.open("hourly.json.gz", "rt"))
except Exception:
    HC = {}


def q_at(rows, t, maxage=600, after=False):
    """(bid, ask) of the last real quote at or before t (or the first at/after t if after=True)."""
    if not rows:
        return None
    ts = [r[0] for r in rows]
    if after:
        i = bisect.bisect_left(ts, t)
        rng = range(i, min(i + 30, len(rows)))
    else:
        i = bisect.bisect_right(ts, t) - 1
        rng = range(i, max(i - 30, -1), -1)
    for j in rng:
        r = rows[j]
        if abs(r[0] - t) > maxage:
            break
        b, a = f(r[1]), f(r[2])
        if b and a and 0 < b < a < 1 and a - b <= 0.08:
            return b, a, r[0]
    return None


def fee(p, C):
    return math.ceil(7 * C * p * (1 - p)) / 100


def roi_bet(price, win):
    C = math.floor(25 / price)
    cost = C * price + fee(price, C)
    return (C * win - cost) / cost


def boot(rows, n=2000):
    byg = collections.defaultdict(list)
    for g, r in rows:
        byg[g].append(r)
    ks = list(byg); out = []
    random.seed(7)
    for _ in range(n):
        s = []
        for k in random.choices(ks, k=len(ks)):
            s += byg[k]
        out.append(sum(s) / len(s))
    out.sort()
    return out[int(.05 * n)], out[int(.95 * n)]


def summ(name, rows):
    """rows: (game, roi, time)"""
    if not rows:
        print(f"{name:46s} n=0"); return
    rows = sorted(rows, key=lambda x: x[2]); h = len(rows) // 2
    roi = sum(r[1] for r in rows) / len(rows); lo, hi = boot([(r[0], r[1]) for r in rows])
    h1 = sum(r[1] for r in rows[:h]) / max(h, 1); h2 = sum(r[1] for r in rows[h:]) / max(len(rows) - h, 1)
    print(f"{name:46s} n={len(rows):5d} games={len({r[0] for r in rows}):4d} ROI={roi * 100:+6.1f}% CI=[{lo * 100:+6.1f},{hi * 100:+6.1f}] halves {h1 * 100:+6.1f}/{h2 * 100:+6.1f}")


def team_of(ticker):
    return ticker.split("-")[2][:3]


def pkey(ticker):
    return ticker.rsplit("-", 1)[0]


# ---------------- late scratch ----------------
games = collections.defaultdict(list)
for t, v in LC.items():
    if t in P:
        games[v["gid"]].append(t)
res = collections.defaultdict(list); moves = collections.defaultdict(list); n_events = 0
for gid, ts in games.items():
    tip = LC[ts[0]]["tip"]
    scr = [t for t in ts if P[t]["result"] == "scalar"]
    if not scr:
        continue
    by_player = collections.defaultdict(list)
    for t in scr:
        by_player[pkey(t)].append(t)
    for pk, mk in by_player.items():
        last = [max((r[0] for r in LC[t]["m"] if f(r[1]) and f(r[2]) and f(r[1]) > 0), default=None) for t in mk]
        last = [x for x in last if x]
        if not last:
            continue
        news = max(last)                       # his ladder stops quoting when the scratch is announced
        if not (tip - 4 * 3600 < news < tip - 60):
            continue                            # quoting right up to tip = no pregame news to trade
        n_events += 1
        team = team_of(mk[0])
        for t in ts:
            m = P[t]
            if m["result"] not in ("yes", "no") or pkey(t) == pk:
                continue
            win = 1.0 if m["result"] == "yes" else 0.0
            side = "mate" if team_of(t) == team else "opp"
            rows = LC[t]["m"]
            pre = q_at(rows, news - 20 * 60, maxage=1800)
            for lag in (1, 5, 15):
                q = q_at(rows, news + lag * 60, maxage=900, after=True)
                if q and q[2] < tip and 0.05 <= q[1] <= 0.95:
                    res[(side, lag)].append((gid, roi_bet(q[1], win), news))
                    if pre and side == "mate" and lag == 15:
                        moves["mate"].append(((q[0] + q[1]) / 2 - (pre[0] + pre[1]) / 2, win - (pre[0] + pre[1]) / 2))
            if pre and 0.05 <= pre[1] <= 0.95:
                res[(side, "pre20")].append((gid, roi_bet(pre[1], win), news))

print(f"late-scratch events with pregame news: {n_events}")
for side in ("mate", "opp"):
    for lag in ("pre20", 1, 5, 15):
        summ(f"{'teammates' if side == 'mate' else 'opponents'} overs, {'20 min before news' if lag == 'pre20' else f'{lag} min after news'}", res[(side, lag)])
if moves["mate"]:
    mv = moves["mate"]
    print(f"teammates: price moved {100 * sum(a for a, _ in mv) / len(mv):+.1f}c by 15 min after the news; "
          f"result minus pre-news price {100 * sum(b for _, b in mv) / len(mv):+.1f}c (n={len(mv)})")

# ---------------- game lines: calibration at T-3h / T-1h (hourly candles) ----------------
if HC:
    print("\ngame lines calibration (buy YES at ask), by price bin")
    for lab, off in (("T-3h", 3 * 3600), ("T-1h", 3600)):
        bins = collections.defaultdict(list); allr = []
        for t, v in HC.items():
            m = L.get(t)
            if not m or m.get("result") not in ("yes", "no"):
                continue
            q = q_at(v["h"], v["tip"] - off, maxage=3 * 3600)
            if not q:
                continue
            win = 1.0 if m["result"] == "yes" else 0.0
            mid = (q[0] + q[1]) / 2
            bins[min(int(mid * 10), 9)].append((win, mid))
            for side, price, w in (("YES", q[1], win), ("NO", 1 - q[0], 1 - win)):
                if 0.05 <= price <= 0.95:
                    allr.append((v["gid"], roi_bet(price, w), v["tip"], m["series"], side, price))
        for b in sorted(bins):
            xs = bins[b]
            print(f"  {lab} {b * 10:2d}-{b * 10 + 10}c n={len(xs):5d} won {100 * sum(w for w, _ in xs) / len(xs):5.1f}% vs price {100 * sum(m for _, m in xs) / len(xs):5.1f}%")
        for ser in ("KXNBAGAME", "KXNBASPREAD", "KXNBATOTAL"):
            for side in ("YES", "NO"):
                summ(f"{lab} {ser} {side} (all)", [(g, r, tt) for g, r, tt, s, sd, _ in allr if s == ser and sd == side])
            summ(f"{lab} {ser} favorites 60-85c", [(g, r, tt) for g, r, tt, s, sd, p in allr if s == ser and 0.60 <= p <= 0.85])
            summ(f"{lab} {ser} longshots 15-40c", [(g, r, tt) for g, r, tt, s, sd, p in allr if s == ser and 0.15 <= p <= 0.40])
