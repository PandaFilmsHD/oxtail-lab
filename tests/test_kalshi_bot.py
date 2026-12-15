"""Offline test of the bot: fake Kalshi server, real RSA signing, no network.
Run:  python tests/test_kalshi_bot.py
"""
import base64, datetime as dt, importlib.util, json, os, pathlib, sys, tempfile

from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import padding, rsa

ROOT = pathlib.Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("kalshi_bot", ROOT / "scripts" / "kalshi_bot.py")
bot = importlib.util.module_from_spec(spec); spec.loader.exec_module(bot)

key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
PEM = key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()).decode()
pub = key.public_key()


class Resp:
    def __init__(self, code, j): self.status_code, self._j, self.text = code, j, json.dumps(j)
    def json(self): return self._j


calls, hosts = [], []
ACCT = {"balance": 20000, "portfolio_value": 0}       # cents
MKT = {}                                              # ticker -> overrides


ORDERS = {}     # order_id -> status for GET/DELETE /portfolio/orders
LIVE_BOOK = {}   # ticker -> real-exchange quote overrides
public = []


def fake_request(method, url, headers=None, json=None, params=None, timeout=None):
    host, path = url.split("/trade-api", 1)
    path = "/trade-api" + path
    if host == bot.HOSTS["live"] and not (headers or {}).get("KALSHI-ACCESS-KEY"):
        assert method == "GET" and "/markets/" in path, f"unsigned call to live that isn't a market read: {method} {path}"
        public.append(path)
        t = path.rsplit("/", 1)[1]
        if t.endswith("-MISSING"):
            return Resp(404, {})
        m = {"ticker": t, "status": "active", "yes_bid_dollars": "0.4700", "yes_ask_dollars": "0.4900"}
        m.update(LIVE_BOOK.get(t, {}))
        return Resp(200, {"market": m})
    hosts.append(host)
    sig = base64.b64decode(headers["KALSHI-ACCESS-SIGNATURE"])
    pub.verify(sig, f"{headers['KALSHI-ACCESS-TIMESTAMP']}{method}{path}".encode(),   # raises if signing is wrong
               padding.PSS(mgf=padding.MGF1(hashes.SHA256()), salt_length=padding.PSS.DIGEST_LENGTH), hashes.SHA256())
    calls.append((method, path, json))
    if path.endswith("/portfolio/balance"):
        return Resp(200, dict(ACCT))
    if "/markets/" in path:
        t = path.rsplit("/", 1)[1]
        if t.endswith("-MISSING"):
            return Resp(404, {"error": "not found"})
        m = {"ticker": t, "status": "active", "yes_bid_dollars": "0.4700", "yes_ask_dollars": "0.4900"}
        m.update(MKT.get(t, {}))
        return Resp(200, {"market": m})
    if "/portfolio/orders/" in path or (method == "DELETE" and "/portfolio/events/orders/" in path):
        oid = path.rsplit("/", 1)[1]
        if method == "DELETE":
            ORDERS[oid]["status"] = "canceled"; return Resp(200, {"order": ORDERS[oid]})
        return Resp(200, {"order": ORDERS.get(oid, {"status": "executed", "fill_count": "0"})})
    if path.endswith("/portfolio/events/orders"):
        if not json["post_only"]:
            return Resp(201, {"order_id": "o-take", "fill_count": json["count"], "remaining_count": "0", "ts_ms": 1})
        return Resp(201, {"order_id": "o1", "fill_count": "0.00", "remaining_count": json["count"], "ts_ms": 1})
    return Resp(404, {})


def setup(picks, cfg=None):
    tmp = pathlib.Path(tempfile.mkdtemp())
    (tmp / "picks.json").write_text(json.dumps({"kalshi": {"buys": picks}}))
    c = {"bankroll": 200.0, "max_day_risk": 20.0, "demo_take": False}      # small numbers keep the math easy to read
    c.update(cfg or {})
    (tmp / "config.json").write_text(json.dumps({"bot": c}))
    bot.PICKS, bot.STATE, bot.CONFIG = tmp / "picks.json", tmp / "state.json", tmp / "config.json"
    calls.clear(); hosts.clear()


def orders():
    return [c[2] for c in calls if c[1].endswith("/events/orders")]


def state():
    return json.loads(bot.STATE.read_text()) if bot.STATE.exists() else {}


def pick(label, ticker, p, player, game, side="Yes", news=None, hours=3):
    kick = (dt.datetime.now(dt.timezone.utc) + dt.timedelta(hours=hours)).isoformat()
    return {"label": label, "side": side, "p": p, "edge": p - 48, "kick": kick, "ticker": ticker,
            "player": player, "game": game, "news": news or []}


def run_take():
    """demo_take: unfilled resting orders get canceled and re-bought at the demo ask, fee counted"""
    kick = (dt.datetime.now(dt.timezone.utc) + dt.timedelta(hours=30)).isoformat()
    pk = lambda lab, t, p: {"label": lab, "side": "No", "p": p, "edge": 9, "kick": kick, "ticker": t, "player": None,
                            "game": t, "news": [], "angle": True}
    setup([pk("G1 under 46.5", "T-G1", 70), pk("G2 under 45.5", "T-G2", 70), pk("G3 under 40.5", "T-G3", 56)],
          {"demo_take": True, "max_day_risk": 100.0, "angle_lead_hours": 48})
    today = dt.datetime.now(bot.PT).date().isoformat()
    old = lambda t, oid: {"ticker": t, "side": "No", "label": t, "game": t, "player": None, "kick": kick, "count": 10,
                          "price": 50, "p": 70, "risk": 5.0, "quote": "live", "day": today, "order_id": oid, "at": "x"}
    bot.STATE.write_text(json.dumps({"orders": [old("T-G1", "r1"), old("T-G2", "r2")], "env": "demo",
                                     "week": dt.datetime.now(bot.PT).strftime("%G-W%V"), "week_start_bank": 200}))
    ORDERS.clear(); ORDERS.update(r1={"status": "resting", "fill_count": "0"}, r2={"status": "resting", "fill_count": "4"})
    bot.main()
    o = orders(); S = state()
    assert [x["ticker"] for x in o] == ["T-G1"], o            # G1 re-bought, G2 kept its 4 filled, G3 edge too small after fee
    assert o[0]["post_only"] is False and o[0]["price"] == "0.4700"   # NO at the 53c ask = sell YES at 47c
    assert ORDERS["r1"]["status"] == "canceled" and ORDERS["r2"]["status"] == "canceled"
    g2 = next(x for x in S["orders"] if x["ticker"] == "T-G2"); assert g2["count"] == 4 and g2["done"]
    g1 = [x for x in S["orders"] if x["ticker"] == "T-G1"]; assert len(g1) == 1 and g1[0]["taker"] and g1[0]["fee_c"] > 0
    print("demo take: ok")


def run():
    bot.requests.request = fake_request
    posted = []
    bot.requests.post = lambda url, json=None, **k: posted.append(json)
    os.environ["DISCORD_KALSHI"] = "https://discord.example/hook"
    sys.modules["notify"] = type(sys)("notify"); pushes = []
    sys.modules["notify"].send = lambda *a, **k: pushes.append(a)
    os.environ.update(KALSHI_DEMO_KEY_ID="kid", KALSHI_DEMO_PRIVATE_KEY=PEM)
    for k in ("KALSHI_ENV", "KALSHI_LIVE_CONFIRM", "KALSHI_LIVE_KEY_ID", "KALSHI_LIVE_PRIVATE_KEY"):
        os.environ.pop(k, None)
    sys.argv = ["x"]

    # 1. the original scenario: limits, skips, YES/NO pricing, signing
    setup([pick("A 50+ yds", "T-A", 56, "A", "X-Y"), pick("A catches", "T-A2", 60, "A", "X-Y"),
           pick("B under", "T-B", 57, "B", "X-Y", side="No"), pick("C small edge", "T-C", 49.5, "C", "Z-W"),
           pick("D questionable", "T-D", 70, "D", "Z-W", news=["D is questionable (hamstring)"]),
           pick("E missing", "T-MISSING", 70, "E", "Z-W"), pick("F too far", "T-F", 70, "F", "Q-R", hours=48),
           pick("G closed", "T-G", 70, "G", "Q-R")])
    MKT["T-G"] = {"status": "closed"}
    bot.main()
    labels = [o["label"] for o in state()["orders"]]
    assert "A catches" in labels and "A 50+ yds" not in labels, "one bet per player per game"
    for bad in ("C small edge", "D questionable", "E missing", "F too far", "G closed"):
        assert bad not in labels, bad
    b = next(o for o in orders() if o["ticker"] == "T-B")
    assert b["side"] == "ask" and b["price"] == "0.4800", b      # NO ask 53c, rest at 52c = sell YES at 48c
    a = next(o for o in orders() if o["ticker"] == "T-A2")
    assert a["side"] == "bid" and a["price"] == "0.4800" and a["post_only"] is True
    assert a["time_in_force"] == "good_till_canceled" and a["self_trade_prevention_type"] == "maker"
    assert all(o["risk"] <= 200 * 0.02 + 1e-9 for o in state()["orders"]), "2% cap"
    print("ok  limits, skips, pricing, signing")
    assert len(posted) == len(state()["orders"]) and all("Pay up to" in p_["content"] for p_ in posted), posted
    assert len(pushes) == len(posted), pushes
    assert all(p_["allowed_mentions"] == {"parse": []} for p_ in posted), "no ID set: must not ping anyone"
    print("ok  one Discord alert + one phone push per bet, with the most to pay")

    calls.clear(); bot.main()
    assert not orders(), "re-ordered same ticker"
    print("ok  no duplicate orders on rerun")

    # 1b. with an ID set, it @s exactly that user
    posted.clear()
    setup([pick("Z", "T-Z", 62, "Z", "ZZ")], cfg={"discord_user_id": "123456789012345678"})
    bot.main()
    assert posted and posted[0]["content"].startswith("<@123456789012345678>") and posted[0]["allowed_mentions"] == {"users": ["123456789012345678"]}, posted
    print("ok  @mentions Alex only")

    # 2. a huge demo balance still sizes off the $200 bankroll
    ACCT.update(balance=10_000_00)
    setup([pick("H", "T-H", 62, "H", "M-N")])
    bot.main()
    o = state()["orders"][0]
    assert o["risk"] <= 4.0 + 1e-9, f"sized off real demo balance: {o}"
    print(f"ok  $10k demo balance still bets ${o['risk']:.2f} (2% of $200)")

    # 3. buying positions moves cash into positions: must NOT trip the weekly stop
    ACCT.update(balance=20000, portfolio_value=0)
    setup([pick("I", "T-I", 62, "I", "M-N")])
    bot.main()                                    # week starts at $200 total
    ACCT.update(balance=16000, portfolio_value=4000)   # $40 now in positions, total still $200
    S = state(); S["orders"] = []; bot.STATE.write_text(json.dumps(S))
    calls.clear(); bot.main()
    assert orders(), "weekly stop fired just because cash went into positions"
    print("ok  weekly stop ignores money sitting in open bets")

    # 4. a real 15%+ drawdown does stop it
    ACCT.update(balance=15000, portfolio_value=1000)   # total $160 = -20%
    S = state(); S["orders"] = []; bot.STATE.write_text(json.dumps(S))
    calls.clear(); bot.main()
    assert not orders(), "kept betting after a 20% loss"
    print("ok  weekly stop at -15%")

    # 5. daily budget trims the last bet instead of blocking the day
    ACCT.update(balance=20000, portfolio_value=0)
    setup([pick(f"P{i}", f"T-P{i}", 66, f"P{i}", f"G{i}") for i in range(8)], cfg={"max_bet_pct": 4.0})
    bot.main()
    spent = sum(o["risk"] for o in state()["orders"])
    assert spent <= 20 + 1e-9 and spent >= 19, f"daily total {spent}"
    print(f"ok  daily cap: ${spent:.2f} placed of $20")

    # 6. demo book is thin (30c/60c) but the real book is tight: price + spread come from the real book
    MKT["T-R"] = {"yes_bid_dollars": "0.3000", "yes_ask_dollars": "0.6000"}
    LIVE_BOOK["T-R"] = {"yes_bid_dollars": "0.5200", "yes_ask_dollars": "0.5300"}
    MKT["T-S"] = {"yes_bid_dollars": "0.3000", "yes_ask_dollars": "0.4000"}     # demo ask already under our price
    LIVE_BOOK["T-S"] = {"yes_bid_dollars": "0.5200", "yes_ask_dollars": "0.5300"}
    LIVE_BOOK["T-W"] = {"yes_bid_dollars": "0.4000", "yes_ask_dollars": "0.5000"} # wide on the real book too
    setup([pick("R", "T-R", 62, "R", "J"), pick("S", "T-S", 62, "S", "K"), pick("W", "T-W", 62, "W", "L")])
    public.clear(); bot.main()
    r = next(o for o in orders() if o["ticker"] == "T-R")
    assert r["price"] == "0.5200" and r["post_only"] is True, r                  # 1c under the REAL ask
    s_ = next(o for o in orders() if o["ticker"] == "T-S")
    assert s_["post_only"] is False, s_                                          # would cross demo, so take it
    assert "T-W" not in [o["ticker"] for o in orders()], "real spread 10c should skip"
    assert public and all(h == bot.HOSTS["demo"] for h in hosts), "signed request went somewhere other than demo"
    print("ok  prices from the real book, orders on demo, nothing signed to production")

    # 7. the real defaults: $1,250 bankroll, $25 unit, $100 a day
    ACCT.update(balance=500_000, portfolio_value=0)
    tmp = pathlib.Path(tempfile.mkdtemp())
    (tmp / "picks.json").write_text(json.dumps({"kalshi": {"buys": [pick(f"U{i}", f"T-U{i}", 70, f"U{i}", f"H{i}") for i in range(8)]}}))
    bot.PICKS, bot.STATE, bot.CONFIG = tmp / "picks.json", tmp / "state.json", tmp / "none.json"
    calls.clear(); bot.main()
    risks = [o["risk"] for o in state()["orders"]]
    assert max(risks) <= 25 + 1e-9 and max(risks) >= 24, risks
    assert sum(risks) <= 100 + 1e-9, risks
    print(f"ok  real defaults: biggest bet ${max(risks):.2f}, day total ${sum(risks):.2f} of $100")
    ACCT.update(balance=20000)

    # 8. kill switch
    setup([pick("K", "T-K", 66, "K", "G")], cfg={"enabled": False})
    bot.main()
    assert not calls, "disabled bot still called Kalshi"
    print("ok  kill switch")

    # 8b. catches and rec yds props are off for the bot (other props still go)
    cp, rp, yp = pick("M 4+ catches", "T-M1", 66, "M", "G1"), pick("N 60+ rush yds", "T-N1", 66, "N", "G2"), pick("O 60+ rec yds", "T-O1", 66, "O", "G3")
    cp.update(type="prop", market="Catches"); rp.update(type="prop", market="Rush yds"); yp.update(type="prop", market="Rec yds")
    setup([cp, rp, yp]); bot.main()
    tk = [o["ticker"] for o in orders()]
    assert "T-M1" not in tk and "T-O1" not in tk and "T-N1" in tk, tk
    print("ok  catches and rec yds props skipped")

    # 8c. game-total unders need the bad-weather angle
    wu, nu = pick("A @ B under 46.5", "T-WU", 66, None, "G4"), pick("C @ D under 46.5", "T-NU", 66, None, "G5")
    wu.update(type="game", kind="total_no", wx=True); nu.update(type="game", kind="total_no", wx=False)
    setup([wu, nu]); bot.main()
    tk = [o["ticker"] for o in orders()]
    assert "T-WU" in tk and "T-NU" not in tk, tk
    print("ok  unders without bad weather skipped")

    # 9. live is refused without the confirm phrase, even with live keys present
    os.environ.update(KALSHI_ENV="live", KALSHI_LIVE_KEY_ID="kid", KALSHI_LIVE_PRIVATE_KEY=PEM)
    setup([pick("L", "T-L", 66, "L", "G")])
    bot.main()
    assert hosts and all(h == bot.HOSTS["demo"] for h in hosts), set(hosts)
    os.environ["KALSHI_LIVE_CONFIRM"] = "yes"          # anything but the exact phrase
    setup([pick("L", "T-L", 66, "L", "G")]); bot.main()
    assert all(h == bot.HOSTS["demo"] for h in hosts), set(hosts)
    print("ok  live blocked without KALSHI_LIVE_CONFIRM=yes-real-money")

    print("ALL BOT TESTS PASSED")


if __name__ == "__main__":
    run()
    run_take()
