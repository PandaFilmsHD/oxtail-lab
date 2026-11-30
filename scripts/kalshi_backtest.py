"""Backtest: what would the v2 prop model have bet on Kalshi, at the real prices, and how would it have done?

Model side: walk-forward v2 projections (each player-week predicted only from data before it), saved by the v2 fit
as research/v2_pred_2025.json.gz (season, week, name, team, game_id, stat, pos, mean).
Market side: data/kalshi_hist (settled Kalshi NFL markets + candles), pulled by kalshi_history.py.

Prices used (never anything after kickoff, props keep trading in-game):
  open  = first hourly ask after the market opened, still before kickoff
  kick  = last hourly ask that closed before kickoff  (kickoff = Kalshi's expected expiration minus 3h)
Buying YES pays the YES ask; buying NO pays 1 minus the YES bid. Maker orders: no fee (we rest 1c under, so this is the
optimistic case; taker fee ceil(7 x contracts x p x (1-p)) cents per $25 order is reported too). Voided (DNP) props pay their settlement value (about the pregame price).

  python scripts/kalshi_backtest.py            prints the report and writes data/kalshi_backtest.json
"""
import collections, datetime as dt, gzip, json, math, pathlib, re, sys
import numpy as np

ROOT = pathlib.Path(__file__).resolve().parents[1]
H = ROOT / "data" / "kalshi_hist"
PRED = ROOT / "research" / "v2_pred_2025.json.gz"
FITS = ROOT / "data" / "prop_dists_v2.json"
STAT = {"KXNFLRECYDS": "rec_yds", "KXNFLREC": "rec", "KXNFLRSHYDS": "rush_yds", "KXNFLPASSYDS": "pass_yds",
        "KXNFLPASSTDS": "pass_tds", "KXNFLANYTD": "td"}
MON = {m: i + 1 for i, m in enumerate("JAN FEB MAR APR MAY JUN JUL AUG SEP OCT NOV DEC".split())}
FIX = {"JAC": "JAX", "LAR": "LA", "WSH": "WAS", "LVR": "LV", "ARZ": "ARI"}


def key(n):
    n = re.sub(r"\b(jr|sr|ii|iii|iv|v)\b\.?", "", (n or "").lower())
    return "".join(ch for ch in n if ch.isalpha())


def ts(s):
    return dt.datetime.fromisoformat(s.replace("Z", "+00:00")).timestamp()


def f(x):
    try:
        return float(x)
    except (TypeError, ValueError):
        return None


KICKS = json.loads((ROOT / "data" / "nfl_kickoffs.json").read_text()) if (ROOT / "data" / "nfl_kickoffs.json").exists() else {}


def kickoff(m):
    """Real kickoff: first snap from nflverse play-by-play (5 min margin). Kalshi's expected expiration is NOT always kickoff + 3h
    (for ~40% of yards props it's ~3h later), so the fallback is the earlier of expiration - 3h and close - 3.6h."""
    ev = m["event_ticker"].split("-")[1]
    teams = ev[7:]
    for a_, b_ in FIX.items():
        teams = teams.replace(a_, b_)
    yy = 2000 + int(ev[:2]); season = yy if MON.get(ev[2:5], 1) >= 8 else yy - 1
    t = KICKS.get(f"{season}|{teams}")
    if t:
        return ts(t) - 300
    return min(ts(m.get("expected_expiration_time") or m["close_time"]) - 3 * 3600, ts(m["close_time"]) - 3.6 * 3600)


def prices(m, c):
    """(open, kick) as (yes_bid, yes_ask) pairs, both strictly before kickoff"""
    kick = kickoff(m)
    # real two-sided quotes only: many hourly candles are empty books (bid 0 / ask 99c), which are not prices anyone could trade
    rows = [r for r in (c.get("h") or []) if r[0] and r[0] <= kick and f(r[2]) and f(r[1])]
    rows = [r for r in rows if 0 < f(r[1]) < f(r[2]) < 1 and f(r[2]) - f(r[1]) <= 0.08]
    if rows and kick - rows[-1][0] > 3 * 3600:      # last real quote must be within 3h of kickoff
        rows = []
    if not rows:
        return None, None, kick
    o, k = rows[0], rows[-1]
    return (f(o[1]), f(o[2])), (f(k[1]), f(k[2])), kick


def main():
    M = json.load(gzip.open(H / "markets.json.gz", "rt"))
    C = json.load(gzip.open(H / "candles.json.gz", "rt"))
    P = json.load(gzip.open(PRED, "rt"))
    F = json.load(open(FITS))["fits"] if "fits" in json.load(open(FITS)) else json.load(open(FITS))
    from scipy import stats as ss
    idx = {}
    for r in P:
        a, h = r["game_id"].split("_")[2:4]
        idx[(key(r["name"]), a + h, r["stat"])] = r
    rows, miss = [], collections.Counter()
    for t, m in M.items():
        st = STAT.get(m["series"])
        if not st or t not in C or m.get("result") not in ("yes", "no", "scalar"):
            continue
        ev = m["event_ticker"].split("-")[1]                  # 25DEC29LAATL
        teams = ev[7:]
        name = (m.get("yes_sub_title") or m.get("title") or "").split(":")[0].split(" records")[0]
        teams_n = teams
        for a_, b_ in FIX.items():
            teams_n = teams_n.replace(a_, b_)
        r = idx.get((key(name), teams_n, st)) or idx.get((key(name), teams, st))
        if not r:
            miss[st] += 1; continue
        line = m.get("floor_strike")
        if line is None:
            continue
        o, k, kick = prices(m, C[t])
        if not k:
            miss["no_price"] += 1; continue
        mu, pos = r["mean"], r["pos"]
        fit = F.get(f"{st}|{pos}") or {}
        if st in ("rec", "pass_tds", "td"):
            lam = max(mu, 1e-6)
            if st == "rec":
                rr = fit.get("nb_r", 10.0); p = float(ss.nbinom.sf(math.floor(line), rr, rr / (rr + lam)))
            else:
                p = float(ss.poisson.sf(math.floor(line), lam))
        else:
            B = fit.get("buckets")
            if not B:
                continue
            b = next((b for b in B if mu <= b["hi"]), B[-1])
            p = float(np.mean(mu * np.array(b["ratios"]) > line))
        rows.append({"t": t, "st": st, "pos": pos, "line": line, "p": p, "y": 1.0 if m["result"] == "yes" else 0.0 if m["result"] == "no" else float(m.get("settlement_value_dollars") or 0.5), "open": o, "kick": k,
                     "vol": f(m.get("volume_fp") or m.get("volume")) or 0, "week": r["week"], "season": r["season"]})
    print(f"matched {len(rows)} markets; unmatched {dict(miss)}")
    out = {"n": len(rows), "by": {}}

    def bet(x, when, side, fee):
        bid, ask = x[when]
        c = ask if side == "Y" else 1 - bid
        q = x["p"] if side == "Y" else 1 - x["p"]
        pay = x["y"] if side == "Y" else 1 - x["y"]
        n_ = max(1, round(25 / max(c, 0.01)))   # $25 order; Kalshi rounds the taker fee UP per order
        cost = c + (math.ceil(7 * n_ * c * (1 - c) - 1e-9) / 100 / n_ if fee else 0)
        return c, q, pay - cost, cost

    for when in ("open", "kick"):
        for fee in (False, True):
            for thr in (0.03, 0.05, 0.08):
                bands = collections.defaultdict(lambda: [0, 0.0, 0.0, 0, 0.0])   # n, profit, staked, wins, sum q
                for x in rows:
                    if not x[when]:
                        continue
                    for side in ("Y", "N"):
                        c, q, pr, cost = bet(x, when, side, fee)
                        if not (0.02 <= c <= 0.98) or q - c < thr:
                            continue
                        bd = "lt25" if c < .25 else "25-50" if c < .5 else "50-67" if c <= .67 else "67up"
                        for k_ in (f"all", f"band {bd}", f"stat {x['st']}", f"bot 35-67 {x['st']}" if .35 <= c <= .67 else None):
                            if not k_:
                                continue
                            a = bands[k_]; a[0] += 1; a[1] += pr; a[2] += cost; a[3] += pr > 0; a[4] += q
                lab = f"{when} {'taker' if fee else 'maker'} edge>={int(thr * 100)}"
                out["by"][lab] = {k_: {"n": a[0], "roi": round(100 * a[1] / a[2], 1) if a[2] else None, "hit": round(100 * a[3] / a[0], 1),
                                        "said": round(100 * a[4] / a[0], 1)} for k_, a in bands.items()}
    # how much of the model's edge over the KICKOFF price is real, by band (same fit as props_lab.kal_calib)
    def fit_s(xs):
        best = None
        for i in range(0, 31):
            s_ = i / 20; ll = 0.0
            for c, q, y in xs:
                z = min(max(c + s_ * (q - c), .01), .99); ll += y * math.log(z) + (1 - y) * math.log(1 - z)
            best = max(best or (ll, s_), (ll, s_))
        return best[1]
    cal = collections.defaultdict(list)
    for x in rows:
        bid, ask = x["kick"]; mid = (bid + ask) / 2
        if not .02 < mid < .98:
            continue
        bd = "lt25" if mid < .25 else "25-50" if mid < .5 else "50-75" if mid < .75 else "75up"
        cal[bd].append((mid, x["p"], x["y"])); cal["all"].append((mid, x["p"], x["y"])); cal[x["st"]].append((mid, x["p"], x["y"]))
    out["calib_s"] = {k_: {"n": len(v), "s": fit_s(v)} for k_, v in cal.items()}
    (ROOT / "data" / "kalshi_backtest.json").write_text(json.dumps(out, indent=1))
    for lab in ("kick maker edge>=3", "kick maker edge>=5", "open maker edge>=5", "kick taker edge>=5"):
        print("\n" + lab)
        for k_, v in sorted(out["by"].get(lab, {}).items()):
            print(f"  {k_:28s} n={v['n']:5d} roi {v['roi']:+6.1f}%  hit {v['hit']:5.1f}% (said {v['said']:5.1f}%)")
    print("\nhow much of the model's edge vs the kickoff price is real (s):", {k_: v for k_, v in out["calib_s"].items()})


if __name__ == "__main__":
    main()
