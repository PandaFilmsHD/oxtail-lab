"""Oxtail Kalshi bot: places Prop Lab's best Kalshi buys as limit orders, with hard safety rules.

DEMO ONLY by default. It talks to Kalshi's demo exchange (fake money) unless BOTH of these are set:
    KALSHI_ENV=live   and   KALSHI_LIVE_CONFIRM=yes-real-money
Otherwise it refuses to touch production.

Secrets (GitHub repo > Settings > Secrets and variables > Actions):
    KALSHI_DEMO_KEY_ID        the Key ID from demo.kalshi.co
    KALSHI_DEMO_PRIVATE_KEY   the whole text of the .pem file (BEGIN ... END lines included)
    DISCORD_KALSHI            (optional) posts every order there, tagged [DEMO]

Run:  python scripts/kalshi_bot.py          (places orders)
      python scripts/kalshi_bot.py --dry    (prints what it would do, places nothing)

Rules live in RULES below and can be overridden in config.json under "bot". Set "enabled": false there to shut it off.
"""
import base64, datetime as dt, hashlib, json, math, os, pathlib, re, sys, time, uuid
from zoneinfo import ZoneInfo
import requests

ROOT = pathlib.Path(__file__).resolve().parents[1]
PICKS = ROOT / "docs" / "data" / "props_lab.json"
STATE = ROOT / "data" / "bot_state.json"
CONFIG = ROOT / "config.json"

RULES = {
    "enabled": True,          # kill switch
    "min_price": 35,          # cents. Nothing cheaper (longshots lost 13% in Prop Lab's own history)
    "max_price": 67,          # cents. Alex's bot rule: -200 or better (67c). Edges above 50c are already shrunk hard by the calibration
    "min_edge": 3.0,          # points: our chance minus our limit price (maker orders pay no fee)
    "bankroll": 1250.0,       # $ the bot treats as its bankroll (min of this and the real balance), so demo sizes match real life
    "max_bet_pct": 2.0,       # % of bankroll on any one bet: 2% of $1,250 = one $25 unit
    "kelly_mult": 0.25,       # quarter Kelly, then capped by max_bet_pct
    "max_day_risk": 100.0,    # $ placed per day (Pacific) = 4 units
    "week_stop_pct": 15.0,    # stop for the week if bankroll drops this % from the week's start
    "max_per_player_game": 1,
    "skip_markets": ["Catches", "Rec yds"],   # Dec 1 2026: Kalshi catches props lost in the 2025 backtest (maker, one rung per player: -6.6% at open,
                                   # -5.9% at kickoff) and again on 2026 real buys (35-67c: 7-12, -19%).
                                   # Dec 8 2026: rec yds off too. 2025 backtest (maker at open, 35-67c, edge 3+): -3.1% on 1,927, -5.7% at edge 5+;
                                   # held-out 2026 real buys (35-67c, edge 3+, first rung per player): 14-16, -17%. Rush/pass yds stay on.
    "max_per_game": 3,
    "max_spread": 3,          # cents between bid and ask; wider = thin market, skip
    "min_lead_min": 20,       # only pregame: kickoff at least this many minutes away
    "max_lead_hours": 36,     # and not more than this far out (lines still move a lot)
    "angle_lead_hours": 48,   # weather unders: buy as soon as the forecast qualifies, up to 48h out (Kalshi 2025-26: under ~1c pricier per day toward kickoff;
                              # forecast-only retest: +3 rung +17% at T-48/T-24, +12.6% at T-72 (weakest, daily quotes only).
    "cancel_before_kick_min": 5,
    "alert": True,            # @ Alex in #kalshi + phone push for every pick, with the most to pay, so he can place it himself
    "discord_user_id": "",    # Alex's numeric Discord ID (Developer Mode > right-click name > Copy User ID); blank = no @
    "quote_from": "live",     # price + spread rules use the REAL Kalshi order book (public, no key needed);
                              # orders still go to whatever exchange KALSHI_ENV says. Demo's own book is too thin to mean anything.
}
SKIP_NEWS = re.compile(r"question|doubt|game.?time|limited|inactive|\bQ\b", re.I)
HOSTS = {"demo": "https://demo-api.kalshi.co", "live": "https://api.elections.kalshi.com"}
PREFIX = "/trade-api/v2"
PT = ZoneInfo("America/Los_Angeles")   # handles daylight time


def load(p, d):
    try:
        return json.loads(p.read_text())
    except Exception:
        return d


def rules():
    r = dict(RULES)
    r.update((load(CONFIG, {}) or {}).get("bot") or {})
    return r


# ---------------- Kalshi client ----------------
def kal_link(ticker):
    """Kalshi page for the market's event (e.g. KXNFLTOTAL-26DEC06HOUPIT-63 -> kalshi.com/events/KXNFLTOTAL-26DEC06HOUPIT)."""
    parts = (ticker or "").split("-")
    return "https://kalshi.com/events/" + ("-".join(parts[:2]) if len(parts) >= 2 else ticker)


class Kalshi:
    def __init__(self, env, key_id, pem):
        from cryptography.hazmat.primitives import serialization
        self.base = HOSTS[env]
        self.env = env
        self.key_id = key_id
        self.key = serialization.load_pem_private_key(pem.encode(), password=None)

    def _sign(self, ts, method, path):
        from cryptography.hazmat.primitives import hashes
        from cryptography.hazmat.primitives.asymmetric import padding
        msg = f"{ts}{method}{path}".encode()
        sig = self.key.sign(msg, padding.PSS(mgf=padding.MGF1(hashes.SHA256()), salt_length=padding.PSS.DIGEST_LENGTH), hashes.SHA256())
        return base64.b64encode(sig).decode()

    def req(self, method, path, body=None, params=None):
        full = PREFIX + path
        ts = str(int(time.time() * 1000))
        h = {"KALSHI-ACCESS-KEY": self.key_id, "KALSHI-ACCESS-TIMESTAMP": ts,
             "KALSHI-ACCESS-SIGNATURE": self._sign(ts, method, full), "Content-Type": "application/json"}
        r = requests.request(method, self.base + full, headers=h, json=body, params=params, timeout=20)
        if r.status_code >= 400:
            raise RuntimeError(f"{method} {path} -> {r.status_code}: {r.text[:300]}")
        return r.json() if r.text else {}

    def balance(self):
        """(available cash, total = cash + value of open positions), in dollars.
        Available cash drops the moment a bet fills, so the weekly stop has to use the total or it fires on every purchase."""
        j = self.req("GET", "/portfolio/balance")
        cash = float(j["balance_dollars"]) if "balance_dollars" in j else float(j.get("balance", 0)) / 100
        return cash, cash + float(j.get("portfolio_value", 0) or 0) / 100

    def market(self, ticker):
        try:
            return self.req("GET", f"/markets/{ticker}").get("market")
        except RuntimeError as e:
            if "404" in str(e):
                return None
            raise

    def public_market(self, ticker):
        """real-exchange market data, unauthenticated (never signs anything to production)"""
        r = requests.request("GET", HOSTS["live"] + PREFIX + f"/markets/{ticker}", headers={}, timeout=20)
        if r.status_code == 404:
            return None
        if r.status_code >= 400:
            raise RuntimeError(f"GET live /markets/{ticker} -> {r.status_code}")
        return r.json().get("market")

    def buy(self, ticker, side, count, price_c, expire_s, post_only=True, coid=None):
        """side 'Yes' -> bid YES at price. side 'No' -> ask YES at (100 - price), which is buying NO at price."""
        yes_side = "bid" if side == "Yes" else "ask"
        yes_price = price_c if side == "Yes" else 100 - price_c
        body = {"ticker": ticker, "client_order_id": coid or f"oxtail-{uuid.uuid4().hex[:20]}", "side": yes_side,
                "count": f"{count:.2f}", "price": f"{yes_price / 100:.4f}", "time_in_force": "good_till_canceled",
                "self_trade_prevention_type": "maker", "post_only": post_only, "expiration_time": int(expire_s),
                "cancel_order_on_pause": True}
        return self.req("POST", "/portfolio/events/orders", body)

    def order(self, oid):
        j = self.req("GET", f"/portfolio/orders/{oid}")
        return j.get("order", j)

    def cancel(self, oid, ticker=None):
        return self.req("DELETE", f"/portfolio/events/orders/{oid}", params={"market_ticker": ticker} if ticker else None)


def fnum(o, *keys):
    for k in keys:
        if o.get(k) not in (None, ""):
            return float(o[k])
    return 0.0


def taker_fee_c(n, price_c):
    """Kalshi taker fee for the whole order in cents: ceil(7 * n * p * (1-p))"""
    c = price_c / 100
    return math.ceil(7 * n * c * (1 - c) - 1e-9)


def demo_chase(K, S, now, say, live_picks=()):
    """demo only: resting orders 1c under the ask almost never fill, so the paper record goes blank.
    Cancel unfilled leftovers so the main loop can re-buy them at the ask (fee counted)."""
    keep = []
    for o in S["orders"]:
        if o.get("kick", "") <= now.isoformat() or o.get("done") or not o.get("order_id") \
                or (o["ticker"], o["side"]) not in live_picks:    # only cancel what the loop below will re-buy
            keep.append(o); continue
        try:
            st = K.order(o["order_id"])
        except Exception as e:
            print(f"  order check failed {o['label']}: {e}"); keep.append(o); continue
        filled = fnum(st, "fill_count", "fill_count_fp")
        status = (st.get("status") or "").lower()
        if status == "resting":
            try:
                K.cancel(o["order_id"], o["ticker"])
            except Exception as e:
                print(f"  cancel failed {o['label']}: {e}"); keep.append(o); continue
            status = "canceled"
        if filled >= 1:
            o["count"], o["risk"], o["done"] = int(filled), round(int(filled) * o["price"] / 100, 2), True
            keep.append(o)
            say(f"[DEMO] {o['label']}: {int(filled)} filled" + (" (rest canceled to re-buy)" if status == "canceled" else ""))
        elif status in ("canceled", "expired", "cancelled"):
            say(f"[DEMO] {o['label']}: never filled at {o['price']}c, re-buying at the ask")
        else:
            keep.append(o)
    S["orders"] = keep


# ---------------- quotes from a market object ----------------
def cents(m, *keys):
    for k in keys:
        v = m.get(k)
        if v in (None, ""):
            continue
        v = float(v)
        return round(v * 100) if k.endswith("dollars") else round(v)
    return None


def quote(m, side):
    """best bid / ask in cents for the side we buy"""
    yb, ya = cents(m, "yes_bid_dollars", "yes_bid"), cents(m, "yes_ask_dollars", "yes_ask")
    if side == "Yes":
        return yb, ya
    nb = 100 - ya if ya else None
    na = 100 - yb if yb else None
    return nb, na


# ---------------- sizing ----------------
def size(p, price_c, bank, R):
    """quarter Kelly on a $1 contract bought at price_c, capped at max_bet_pct of bankroll"""
    c = price_c / 100
    f = max(0.0, (p - c) / (1 - c)) * R["kelly_mult"]
    dollars = min(f, R["max_bet_pct"] / 100) * bank
    return int(dollars // c)   # whole contracts


# ---------------- main ----------------
def main():
    dry = "--dry" in sys.argv
    R = rules()
    now = dt.datetime.now(dt.timezone.utc)
    log = []
    say = lambda s: (print(s), log.append(s))

    if not R["enabled"]:
        say("bot: disabled in config.json (bot.enabled = false)"); return

    env = os.getenv("KALSHI_ENV", "demo")
    if env == "live" and os.getenv("KALSHI_LIVE_CONFIRM") != "yes-real-money":
        say("bot: KALSHI_ENV=live but KALSHI_LIVE_CONFIRM is not set, staying on demo"); env = "demo"
    kid = os.getenv(f"KALSHI_{env.upper()}_KEY_ID")
    pem = os.getenv(f"KALSHI_{env.upper()}_PRIVATE_KEY")
    if not (kid and pem):
        say(f"bot: no {env} key in secrets (KALSHI_{env.upper()}_KEY_ID / _PRIVATE_KEY), nothing to do"); return
    K = Kalshi(env, kid, pem)
    tag = "[DEMO]" if env == "demo" else "[LIVE $]"

    S = load(STATE, {}) or {}
    S.setdefault("orders", [])
    cash, total = K.balance()
    bank = min(cash, R["bankroll"])
    today = now.astimezone(PT).date().isoformat()
    week = now.astimezone(PT).strftime("%G-W%V")
    if S.get("week") != week:
        S["week"], S["week_start_bank"] = week, total
    if S.get("env") not in (None, env):
        S = {"week": week, "week_start_bank": total, "orders": []}   # never mix demo and live history
    S["env"] = env
    say(f"bot {tag}: sizing off ${bank:.2f} (cash ${cash:.2f}, account ${total:.2f}, week start ${S['week_start_bank']:.2f})")

    if total < S["week_start_bank"] * (1 - R["week_stop_pct"] / 100):
        say(f"bot: down {R['week_stop_pct']:.0f}%+ this week, stopped until next week"); save(S, dry); return

    take = env == "demo" and R.get("demo_take", True)    # demo: buy at the ask so the paper record actually fills
    if take and not dry:
        demo_chase(K, S, now, say, {(b.get("ticker"), b.get("side")) for b in
                                    ((load(PICKS, {}) or {}).get("kalshi", {}).get("buys") or [])})
    placed_today = sum(o["risk"] for o in S["orders"] if o["day"] == today)
    picks = (load(PICKS, {}) or {}).get("kalshi", {}).get("buys") or []
    done = {(o["ticker"], o["side"]) for o in S["orders"]}
    per_game, per_pg, tot_game = {}, {}, set()
    istot = lambda lab: " over " in (lab or "") or " under " in (lab or "")
    for o in S["orders"]:
        if o.get("kick", "") > now.isoformat():
            per_game[o["game"]] = per_game.get(o["game"], 0) + 1
            if istot(o.get("label")):
                tot_game.add(o["game"])
            pg = (o.get("player"), o["game"])
            per_pg[pg] = per_pg.get(pg, 0) + 1

    new, alerts = [], []
    # wind/rain under angles go first: one bet per game, +8% at the line / +13% one rung above, best 24-48h out,
    # so they shouldn't wait behind props for the daily budget
    for x in sorted(picks, key=lambda x: (not x.get("angle"), -(x.get("edge") or 0))):
        why = None
        kick = dt.datetime.fromisoformat(x["kick"].replace("Z", "+00:00"))
        lead = (kick - now).total_seconds() / 60
        game, player = x.get("game", "?"), x.get("player")
        if (x["ticker"], x["side"]) in done: why = "already ordered"
        elif lead < R["min_lead_min"]: why = "too close to kickoff"
        elif lead > (R.get("angle_lead_hours", 72) if x.get("angle") else R["max_lead_hours"]) * 60: why = "too far out"
        elif x.get("kind") == "total_no" and x.get("wx") is False: why = "under without bad weather"   # these lost ~13% on Kalshi in 2025 and 2026
        elif istot(x.get("label")) and game in tot_game: why = "already have a total in this game"   # one rung per game: stacking the ladder isn't extra edge
        elif any(SKIP_NEWS.search(n or "") for n in x.get("news") or []): why = "injury news"
        elif per_game.get(game, 0) >= R["max_per_game"]: why = "game limit"
        elif player and per_pg.get((player, game), 0) >= R["max_per_player_game"]: why = "player limit"
        elif x.get("type") == "prop" and x.get("market") in (R.get("skip_markets") or []): why = f"{x.get('market')} props are off for the bot"
        if why:
            print(f"  skip {x['label']}: {why}"); continue

        m = K.market(x["ticker"])                       # must exist + be open where we trade
        demo_missing = not m
        if demo_missing and not (R["quote_from"] == "live" and env != "live"):
            print(f"  skip {x['label']}: market not on {env}"); continue
        if demo_missing:
            m = {"status": "active"}                       # alert-only: priced from the real book, no demo order
        if (m.get("status") or "active") not in ("active", "open"):
            print(f"  skip {x['label']}: market {m.get('status')}"); continue
        mq = m
        if R["quote_from"] == "live" and env != "live":
            try:
                mq = K.public_market(x["ticker"])
            except Exception as e:
                print(f"  skip {x['label']}: real quote failed ({e})"); continue
            if not mq or (mq.get("status") or "active") not in ("active", "open"):
                print(f"  skip {x['label']}: not open on the real exchange"); continue
        bid, ask = quote(mq, x["side"])
        if not ask:
            print(f"  skip {x['label']}: no ask"); continue
        if bid and ask - bid > R["max_spread"]:
            print(f"  skip {x['label']}: spread {ask - bid}c"); continue
        price = ask - 1                      # rest one cent under the ask, post-only = maker, no fee
        if bid and price < bid:
            price = bid
        p = x["p"] / 100
        edge = 100 * p - price
        if not (R["min_price"] <= price <= R["max_price"]):
            print(f"  skip {x['label']}: price {price}c outside {R['min_price']}-{R['max_price']}"); continue
        if edge < R["min_edge"]:
            print(f"  skip {x['label']}: edge {edge:.1f} at {price}c"); continue
        n = size(p, price, bank, R)
        left = R["max_day_risk"] - placed_today
        n = min(n, int(left * 100 // price))      # trim to what's left of today's budget
        risk = n * price / 100
        if n < 1:
            print(f"  skip {x['label']}: " + ("daily limit reached" if left * 100 < price else "bet rounds to 0 contracts")); continue

        fee = 0
        if take and not demo_missing:
            _, dask = quote(m, x["side"])
            if dask is None:
                print(f"  skip {x['label']}: no demo ask"); continue
            price = dask
            n = size(p, price, bank, R)
            n = min(n, int(left * 100 // price))
            fee = taker_fee_c(max(n, 1), price) / max(n, 1)
            edge = 100 * p - price - fee
            risk = n * price / 100
            if not (R["min_price"] <= price <= R["max_price"]) or edge < R["min_edge"] or n < 1:
                print(f"  skip {x['label']}: demo ask {price}c, edge {edge:.1f} after fee"); continue
        expire = int(kick.timestamp() - 60 * R["cancel_before_kick_min"])
        # on demo the price comes from the real book; if demo's own ask is already at/below it, take it (fills at demo's price, which is <= ours)
        post_only = True
        if take and not demo_missing:
            post_only = False
        elif mq is not m:
            _, dask = quote(m, x["side"])
            if dask is not None and dask <= price:
                post_only = False
        line = f"{tag} {x['label']} ({x['side']}): {n} @ {price}c = ${risk:.2f}, model {x['p']:.1f}%, edge {edge:.1f} pts"
        max_pay = min(int(100 * p - R["min_edge"]), R["max_price"])   # past this the edge is under our minimum (and never above the price cap)
        link = kal_link(x["ticker"])
        alert = (f"🔔 BUY **{x['label']}** ({x['side'].upper()}): set a **limit order at {price}¢** (ask is {ask}¢; a limit that rests pays little or no fee). "
                 f"Not filled in ~15 min? Pay up to **{max_pay}¢**, no more\n"
                 f"${risk:.2f} = {n} contracts · model {x['p']:.0f}% · edge {edge:.1f} pts · kickoff <t:{int(kick.timestamp())}:t>\n"
                 f"👉 [Open on Kalshi]({link}) → **{x['side'].upper()}** → Limit order → {price}¢")
        if dry:
            say("WOULD " + line)
        elif demo_missing:
            if (x["ticker"], x["side"]) not in {tuple(a_) for a_ in S.setdefault("alerted", [])}:
                say("ALERT ONLY (not on demo) " + line); alerts.append((x, alert, price, max_pay))
                S["alerted"].append([x["ticker"], x["side"]]); new.append(line)
        else:
            coid = "oxtail-" + hashlib.sha1(f"{env}|{x['ticker']}|{x['side']}|{today}|{'take' if take else 'rest'}|{now.hour}".encode()).hexdigest()[:24]
            try:
                r = K.buy(x["ticker"], x["side"], n, price, expire, post_only, coid)
            except (RuntimeError, requests.RequestException) as e:
                say(f"  order failed {x['label']}: {e}")
                alerts.append((x, alert, price, max_pay))   # the price came from the real book, so still tell Alex
                continue
            say(line + f" | filled {r.get('fill_count', '0')}/{n}")
            S["orders"].append({"ticker": x["ticker"], "side": x["side"], "label": x["label"], "game": game, "player": player,
                                "kick": kick.isoformat(), "count": n, "price": price, "p": x["p"], "risk": round(risk, 2),
                                "quote": "live" if mq is not m else env, "day": today, "fee_c": round(fee * n, 2), "taker": not post_only, "order_id": r.get("order_id"), "at": now.isoformat(timespec="seconds")})
            new.append(line)
            alerts.append((x, alert, price, max_pay))
            save(S, dry)     # save after every order so a crash later in the run can't cause a repeat
        placed_today += risk
        per_game[game] = per_game.get(game, 0) + 1
        if istot(x.get("label")):
            tot_game.add(game)
        if player:
            per_pg[(player, game)] = per_pg.get((player, game), 0) + 1

    say(f"bot: {len(new) if not dry else 'dry run'} new orders, ${placed_today:.2f} placed today of ${R['max_day_risk']:.0f}")
    save(S, dry)
    hook = os.getenv("DISCORD_KALSHI")
    if hook and new and not dry:
        try:
            if R["alert"]:
                uid = str(R.get("discord_user_id") or "").strip()
                for x, a, _, _ in alerts:     # one message per bet so each one pings; one failure doesn't drop the rest
                    body = {"content": (f"<@{uid}> " if uid else "") + a[:1800],
                            "allowed_mentions": {"users": [uid]} if uid else {"parse": []}}
                    try:
                        rr = requests.post(hook, json=body, timeout=15)
                        if rr is not None and getattr(rr, "status_code", 200) >= 300:
                            print("discord post status", rr.status_code)
                    except Exception as e:
                        print("discord post failed:", e)
                    time.sleep(0 if os.getenv("BOT_TEST") else 1)
            else:
                requests.post(hook, json={"content": "\n".join(new)[:1900]}, timeout=15)
        except Exception as e:
            print("discord post failed:", e)
    if R["alert"] and alerts and not dry:
        try:
            sys.path.insert(0, str(ROOT / "scripts"))
            import notify
            for x, a, price, max_pay in alerts:
              try:
                notify.send(f"💸 Kalshi: {x['label']}", f"Buy {x['side'].upper()} at {price}¢ (max {max_pay}¢). Model {x['p']:.0f}%.",
                            tag=f"kal{x['ticker']}"[:60], click=kal_link(x["ticker"]))
              except Exception as e:
                print("push failed:", e)
        except Exception as e:
            print("push failed:", e)


def save(S, dry):
    if not dry:
        STATE.write_text(json.dumps(S, indent=1))


if __name__ == "__main__":
    main()
