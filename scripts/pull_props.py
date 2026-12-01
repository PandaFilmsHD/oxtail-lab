"""Sportsbook player props (The Odds API) -> expected stats per player for the current NFL week.

Runs at most once a week and only once lines are up (Wednesday or later), to stay inside the free 500 credits/month.
Writes data/props.json: {"week": W, "at": iso, "players": {"Name": {"pass_yds":.., "pass_tds":.., "rush_yds":.., "rec_yds":.., "rec":.., "td_p":..}}}
"""
import os, json, time, math, pathlib, datetime, statistics
import requests

ROOT = pathlib.Path(__file__).resolve().parents[1]
KEY = os.environ.get("ODDS_API_KEY", "").strip()
OUT = ROOT / "data" / "props.json"
RAW = ROOT / "data" / "props_raw.json"      # the actual lines + best prices, for the Prop Lab tab
GODDS = ROOT / "data" / "game_odds.json"
MARKETS = ["player_pass_yds", "player_pass_tds", "player_rush_yds", "player_rush_attempts", "player_reception_yds", "player_receptions", "player_anytime_td"]
API = "https://api.the-odds-api.com/v4/sports/americanfootball_nfl"
CONSENSUS = ("fanduel", "draftkings", "betmgm", "williamhill_us", "fanatics")       # two-way, normal juice: the 'market'
VENUES = ("kalshi", "polymarket", "prizepicks", "underdog", "pick6")               # where Alex can bet from CA
BOOKS = ",".join(CONSENSUS + VENUES)   # 10 bookmakers = billed as 1 region, same credits as regions=us


def prob(price):
    return 100 / (price + 100) if price > 0 else -price / (-price + 100)


def h2h_refresh(now):
    """Fresh moneylines for games kicking off in the next 3h (the ml_book paper test compares Kalshi to them).
    The full game-lines pull only runs about once a week, so without this ml_book never had odds under 2h old and logged nothing.
    Costs 1 credit per pull (h2h only, one region), at most once every 90 min and only in a kickoff window: about 10 to 12 a week."""
    try:
        go_ = json.loads(GODDS.read_text()) if GODDS.exists() else {}
        last = go_.get("h2h_at") or go_.get("at")
        if last and (now - datetime.datetime.fromisoformat(last.replace("Z", "+00:00"))).total_seconds() < 90 * 60:
            return
        ev = requests.get(f"{API}/events", params={"apiKey": KEY}, timeout=30)   # free
        if not ev.ok:
            return
        if not any(0 < (datetime.datetime.fromisoformat(e["commence_time"].replace("Z", "+00:00")) - now).total_seconds() <= 3 * 3600 for e in ev.json()):
            return
        if int(ev.headers.get("x-requests-remaining") or 0) < 150:   # leave room for the weekly props pull
            print("props: moneyline refresh skipped, under 150 credits left"); return
        r = requests.get(f"{API}/odds", params={"apiKey": KEY, "bookmakers": BOOKS, "markets": "h2h", "oddsFormat": "american"}, timeout=30)
        if not r.ok:
            print("props: moneyline refresh failed", r.status_code); return
        games = go_.get("games") or {}
        for g in r.json():
            gd = games.setdefault(g["id"], {"home": g["home_team"], "away": g["away_team"], "at": g["commence_time"], "books": {}})
            gd["books"]["h2h"] = [{"book": bk["key"], "outcomes": [{k: o.get(k) for k in ("name", "price", "point")} for o in mk.get("outcomes", [])]}
                                  for bk in g.get("bookmakers", []) for mk in bk.get("markets", []) if mk["key"] == "h2h"]
        go_.update(games=games, h2h_at=now.isoformat())
        go_.setdefault("at", now.isoformat())
        GODDS.write_text(json.dumps(go_, separators=(",", ":")))
        print(f"props: moneylines refreshed for {len(r.json())} games, credits left {r.headers.get('x-requests-remaining')}")
    except Exception as ex_:
        print("props: moneyline refresh failed", ex_)


def main():
    if not KEY:
        print("props: no ODDS_API_KEY, skipping"); return
    cur = None
    for lp in sorted((ROOT / "data").glob("*/model.json")):
        cur = json.loads(lp.read_text()).get("cur"); break
    now = datetime.datetime.now(datetime.timezone.utc)
    h2h_refresh(now)
    old = json.loads(OUT.read_text()) if OUT.exists() else {}
    raw_old = json.loads(RAW.read_text()) if RAW.exists() else {}
    have_raw = raw_old.get("week") == cur and raw_old.get("v") == 2   # v2 = has DraftKings + Kalshi/Polymarket/pick'em lines
    seen_mk = set().union(*[set(v) for v in (raw_old.get("props") or {}).values()]) if raw_old.get("props") else set()
    has_all = set(MARKETS) - {"player_anytime_td"} <= seen_mk   # a market was added since the last pull -> pull once more
    if old.get("week") == cur and old.get("at") and have_raw and has_all:
        age = (now - datetime.datetime.fromisoformat(old["at"])).total_seconds() / 86400
        if age < 6:   # one full pull a week (about 85 credits) keeps us inside 500 a month
            print(f"props: have week {cur} from {age:.1f} days ago, skipping"); return
    ev = requests.get(f"{API}/events", params={"apiKey": KEY}, timeout=30)   # the events list is free
    ev.raise_for_status()
    soon = any(0 < (datetime.datetime.fromisoformat(e["commence_time"].replace("Z", "+00:00")) - now).total_seconds() < 26 * 3600 for e in ev.json())
    if not have_raw and not soon and (now.weekday() in (0, 1, 2) or (now.weekday() == 3 and now.hour < 15)):
        print("props: props for the new week aren't fully posted until Thursday, skipping"); return
    if int(ev.headers.get("x-requests-remaining") or 999) < 100:
        print("props: under 100 credits left this month, skipping"); return
    events = [e for e in ev.json() if 0 < (datetime.datetime.fromisoformat(e["commence_time"].replace("Z", "+00:00")) - now).total_seconds() < 7 * 86400]
    print(f"props: {len(events)} games in the next 6 days, credits left {ev.headers.get('x-requests-remaining')}")
    lines = {}   # player -> market -> list of (point, over_prob) or td probs
    raw = {}     # player -> market -> list of (book, point, over_price, under_price)
    vn = {}      # player -> market -> venue -> {line, over, under, mult}
    evinfo = []
    left = ev.headers.get("x-requests-remaining")
    # game lines: moneyline, spread, total with the best price at each number (3 credits)
    try:
        go = requests.get(f"{API}/odds", params={"apiKey": KEY, "bookmakers": BOOKS, "markets": "h2h,spreads,totals", "oddsFormat": "american"}, timeout=30)
        if not go.ok:   # a book name the API doesn't know: fall back to the standard US books
            print("props: bookmaker list refused", go.status_code, go.text[:120]); go = requests.get(f"{API}/odds", params={"apiKey": KEY, "regions": "us", "markets": "h2h,spreads,totals", "oddsFormat": "american"}, timeout=30)
        if go.ok:
            games = {}
            for g in go.json():
                gd = games.setdefault(g["id"], {"home": g["home_team"], "away": g["away_team"], "at": g["commence_time"], "books": {}})
                for bk in g.get("bookmakers", []):
                    for mk in bk.get("markets", []):
                        gd["books"].setdefault(mk["key"], []).append({"book": bk["key"], "outcomes": [{k: o.get(k) for k in ("name", "price", "point")} for o in mk.get("outcomes", [])]})
            GODDS.write_text(json.dumps({"at": now.isoformat(), "h2h_at": now.isoformat(), "games": games}, separators=(",", ":")))
            left = go.headers.get("x-requests-remaining")
    except Exception as ex_:
        print("props: game odds failed", ex_)
    for e in events:
        evinfo.append({"id": e["id"], "home": e["home_team"], "away": e["away_team"], "at": e["commence_time"]})
        r = requests.get(f"{API}/events/{e['id']}/odds", params={"apiKey": KEY, "bookmakers": BOOKS, "markets": ",".join(MARKETS), "oddsFormat": "american", "includeMultipliers": "true"}, timeout=30)
        if not r.ok:
            print("props: bookmaker list refused for event", r.status_code, r.text[:120])
            r = requests.get(f"{API}/events/{e['id']}/odds", params={"apiKey": KEY, "regions": "us", "markets": ",".join(MARKETS), "oddsFormat": "american"}, timeout=30)
        if not r.ok:
            print("props: event failed", r.status_code); continue
        for bk in r.json().get("bookmakers", []):
            for mk in bk.get("markets", []):
                outs = mk.get("outcomes", [])
                if mk["key"] == "player_anytime_td":
                    no_ = {o.get("description"): o["price"] for o in outs if o.get("name") == "No"}
                    for o in outs:
                        nm_ = o.get("description") or o.get("name")
                        if o.get("name") != "No" and nm_:
                            raw.setdefault(nm_, {}).setdefault("td", []).append((bk["key"], None, o["price"], no_.get(nm_), e["id"]))
                        if o.get("name") in ("Yes", "Over") or o.get("description"):
                            nm = o.get("description") or o.get("name")
                            if o.get("name") == "No":
                                continue
                            lines.setdefault(nm, {}).setdefault("td", []).append(prob(o["price"]))
                    continue
                by = {}
                for o in outs:
                    by.setdefault(o.get("description"), {})[o.get("name")] = o
                for nm, d in by.items():
                    if bk["key"] in VENUES and d.get("Over", {}).get("point") is not None:
                        vn.setdefault(nm, {}).setdefault(mk["key"], {})[bk["key"]] = {"line": d["Over"]["point"], "over": d["Over"].get("price"),
                                                                                       "under": (d.get("Under") or {}).get("price"), "mult": d["Over"].get("multiplier")}
                        continue   # venue prices are what he can bet, not part of the consensus
                    if "Over" in d and "Under" in d and d["Over"].get("point") is not None:
                        raw.setdefault(nm, {}).setdefault(mk["key"], []).append((bk["key"], d["Over"]["point"], d["Over"]["price"], d["Under"]["price"], e["id"]))
                        po, pu = prob(d["Over"]["price"]), prob(d["Under"]["price"])
                        lines.setdefault(nm, {}).setdefault(mk["key"], []).append((d["Over"]["point"], po / (po + pu)))
        time.sleep(0.2)
        left = r.headers.get("x-requests-remaining")
    players = {}
    for nm, mk in lines.items():
        x = {}
        for k, L in mk.items():
            if k == "td":
                p = statistics.median(L) * 0.95   # strip some of the book's built-in margin
                x["td_p"] = round(min(0.95, p), 3)
                continue
            pt = statistics.median(a for a, _ in L); po = statistics.median(b for _, b in L)
            # the line is roughly the median outcome; nudge by how lopsided the over is, and add the usual mean-over-median skew
            skew = {"player_pass_yds": 1.02, "player_rush_yds": 1.08, "player_rush_attempts": 1.01, "player_reception_yds": 1.08, "player_receptions": 1.03, "player_pass_tds": 1.0}[k]
            val = pt * (1 + (po - 0.5) * 0.25) * skew
            x[{"player_pass_yds": "pass_yds", "player_pass_tds": "pass_tds", "player_rush_yds": "rush_yds", "player_rush_attempts": "rush_att", "player_reception_yds": "rec_yds", "player_receptions": "rec"}[k]] = round(val, 2)
        players[nm] = x
    OUT.write_text(json.dumps({"week": cur, "at": now.isoformat(), "players": players}, sort_keys=True, separators=(",", ":")))
    # main line = the number most books hang; best price at that number; no-vig consensus chance of the over
    R = {}
    for nm, mk in raw.items():
        for k, L in mk.items():
            if k == "td":
                ps = [prob(x[2]) / (prob(x[2]) + prob(x[3])) if x[3] is not None else prob(x[2]) * 0.93 for x in L if x[0] not in VENUES]
                best = max(x[2] for x in L); dk = next((x for x in L if x[0] == "draftkings"), None)
                R.setdefault(nm, {})["td"] = {"yes": best, "p": round(statistics.median(ps or [prob(x[2]) * 0.93 for x in L]), 3), "books": len(L),
                                              "two_way": sum(x[3] is not None for x in L), "event": L[0][4], "dk": {"yes": dk[2], "no": dk[3]} if dk else None}
                continue
            pts = [x[1] for x in L]; main = max(set(pts), key=lambda v: (pts.count(v), -abs(v - statistics.median(pts))))
            at = [x for x in L if x[1] == main]
            pov = statistics.median(prob(x[2]) / (prob(x[2]) + prob(x[3])) for x in at)
            dk = next((x for x in L if x[0] == "draftkings"), None)   # Alex bets DraftKings: keep its own number and prices
            R.setdefault(nm, {})[k] = {"line": main, "over": max(x[2] for x in at), "under": max(x[3] for x in at), "p_over": round(pov, 3), "books": len(at), "event": at[0][4],
                                       "dk": {"line": dk[1], "over": dk[2], "under": dk[3]} if dk else None}
    for nm, mk in vn.items():
        for k, v in mk.items():
            R.setdefault(nm, {}).setdefault(k, {"line": None, "p_over": None, "books": 0, "event": None})["venues"] = v
    RAW.write_text(json.dumps({"v": 2, "week": cur, "at": now.isoformat(), "events": evinfo, "props": R}, separators=(",", ":")))
    print(f"props: {len(players)} players with lines saved for week {cur}, credits left {left if events else '?'}")


if __name__ == "__main__":
    try:
        main()
    except Exception as e:
        print("props: skipped", e)
