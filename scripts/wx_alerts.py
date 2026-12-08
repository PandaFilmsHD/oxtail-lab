"""Forecast change alerts for the weather-under edge (wind 10+ or rain, not snow).

- A game NEWLY qualifies (up to 4 days out): @ Alex on Discord + phone push with the best under on Kalshi
  (the rung ~3 pts above the total), a limit price and a one-tap link. Under prices climb ~1c/day, so earlier is better.
- A game that qualified STOPS qualifying before kickoff (forecast cleared, or turned to snow): tell Alex so he can
  sell the under if he bought it, with the current price to sell at.
Reads data/wx_now.json (written by props_lab.py) and data/kalshi.json; remembers what it sent in data/wx_watch.json.
"""
import datetime, json, os
from pathlib import Path
import requests
import notify

ROOT = Path(__file__).resolve().parent.parent
D = ROOT / "data"
now = datetime.datetime.now(datetime.timezone.utc)
load = lambda p, d: json.loads(p.read_text()) if p.exists() else d
NOW = load(D / "wx_now.json", {}).get("games") or {}
KAL = load(D / "kalshi.json", {}) or {}
ST = load(D / "wx_watch.json", {})
CFG = load(ROOT / "config.json", {})
UID = str(((CFG.get("bot") or {}).get("discord_user_id")) or "").strip()
HOOK = os.getenv("DISCORD_KALSHI", "").strip()
MAX_PRICE = 67


def kal_game(h, a):
    for g in (KAL.get("games") or {}).values():
        if g.get("home") == h and g.get("away") == a:
            return g
    return None


def best_under(g, total):
    """The under rung about 3 pts above the total: (strike, no_bid, no_ask, ticker)."""
    rungs = [q for q in (g or {}).get("total") or [] if q.get("strike") is not None and q.get("no_ask")]
    if not rungs or total is None:
        return None
    q = min(rungs, key=lambda q: abs(q["strike"] - (total + 3)))
    nb = q.get("no_bid") if q.get("no_bid") is not None else (1 - q["ask"] if q.get("ask") else None)
    return q["strike"], nb, q["no_ask"], q.get("ticker")


def link(t):
    p = (t or "").split("-")
    return "https://kalshi.com/events/" + "-".join(p[:2]) if len(p) >= 2 else "https://kalshi.com"


def post(text, title, body, tag, click):
    if HOOK:
        try:
            r = requests.post(HOOK, json={"content": (f"<@{UID}> " if UID else "") + text[:1900],
                                          "allowed_mentions": {"users": [UID]} if UID else {"parse": []}}, timeout=15)
            if r.status_code >= 300:
                print("wx_alerts: discord status", r.status_code)
        except Exception as e:
            print("wx_alerts: discord failed", type(e).__name__)
    try:
        notify.send(title, body, tag=tag, click=click, priority=4)
    except Exception as e:
        print("wx_alerts: push failed", type(e).__name__)


WIND_ONLY_MIN = 12      # wind-only games are the weakest type (+14%, range includes 0), so 10-11 mph wind-only doesn't alert
HOLD_HRS = 3            # a forecast has to qualify for 3 straight hours before we alert (stops buy-then-skip flip-flops)


def strength(x):
    rain, wind = (x.get("rain") or 0) >= 40, (x.get("wind") or 0) >= 10
    if rain and wind:
        return "STRONG", "rain + wind", "full unit"
    if rain:
        return "GOOD", "rain", "full unit"
    if (x.get("wind") or 0) >= WIND_ONLY_MIN:
        return "WEAK", "wind only", "half unit"
    return None, None, None


def why(x):
    bits = []
    if (x.get("wind") or 0) >= 10:
        bits.append(f"wind {x['wind']} mph")
    if (x.get("rain") or 0) >= 40:
        bits.append(f"{x['rain']}% rain")
    return " + ".join(bits) or "bad weather"


for key, x in NOW.items():
    kick = datetime.datetime.fromisoformat(x["kick"].replace("Z", "+00:00"))
    hrs = (kick - now).total_seconds() / 3600
    s = ST.setdefault(key, {"kick": x["kick"]})
    if hrs <= 0:
        continue
    g = kal_game(x["home"], x["away"]); u = best_under(g, x.get("total"))
    tier, kind, size = strength(x) if x["qual"] else (None, None, None)
    if tier:
        s.setdefault("q_since", now.isoformat())
    else:
        s.pop("q_since", None)
    held = tier and (now - datetime.datetime.fromisoformat(s["q_since"])).total_seconds() / 3600 >= HOLD_HRS
    if held and not s.get("alerted") and hrs <= 48:
        s["alerted"] = now.isoformat(); s["why"] = why(x)
        if u and u[2] and u[2] * 100 <= MAX_PRICE:
            strike, nb, na, tk = u
            lim = max(int(round(100 * na)) - 1, int(round(100 * (nb or 0))))
            text = (f"🌧️ **{tier}: weather under is on, {x['away']} @ {x['home']}** ({why(x)} forecast, kickoff <t:{int(kick.timestamp())}:f>). Size: **{size}**.\n"
                    f"Buy **under {strike:g}** (NO) with a **limit at {lim}¢** (ask {round(100 * na)}¢). Total is {x.get('total')}; this rung is ~3 pts above it.\n"
                    f"Bad weather unders made +16% on Kalshi (rain +26%), bought 1 to 2 days out off the forecast (+17%). 👉 [Open on Kalshi]({link(tk)})")
            post(text, f"🌧️ {tier} weather under: {x['away']} @ {x['home']}", f"{why(x)}, {size}. Under {strike:g} limit {lim}¢", f"wx{key}", link(tk))
        else:
            text = (f"🌧️ **Weather under watch: {x['away']} @ {x['home']}** ({why(x)} forecast, kickoff <t:{int(kick.timestamp())}:f>). "
                    f"No Kalshi under at 67¢ or less yet; I'll keep checking.")
            post(text, f"🌧️ Weather watch: {x['away']} @ {x['home']}", why(x), f"wx{key}", None)
            s["alerted"] = None; s["watching"] = now.isoformat()   # alert again once a buyable under shows up
        s["qual"] = True
    elif tier:
        s["qual"] = True
    elif not s.get("alerted"):
        s["qual"] = False
    elif s.get("qual") and not tier and hrs > 0.5 and not s.get("cleared") and s.get("alerted"):
        s["cleared"] = now.isoformat(); s["qual"] = False
        sell = f" The under is bid about **{round(100 * u[1])}¢** right now if you want out." if u and u[1] else ""
        reason = "turned to snow (snow games go OVER)" if x.get("snow") else f"cleared (now wind {x.get('wind')} mph, {x.get('rain') or 0}% rain)"
        text = (f"☀️ **Forecast {reason}: {x['away']} @ {x['home']}**. The weather under no longer qualifies, so don't add to it. "
                f"If you already bought it, just HOLD: once a forecast clears the bet is about a coin flip, and selling costs you the spread (about 7 to 9% in tests).")
        post(text, f"☀️ Forecast cleared: {x['away']} @ {x['home']}", f"Weather under no longer qualifies.{sell.replace('**', '')}", f"wx{key}", link(u[3]) if u else None)

# ---------- early trend pings, 2 to 7 days out ----------
# Alex buys some unders early (better prices before the public moves the line), so ping when a forecast crosses
# a rain step (40/50/60/70%) or a wind step (12/15 mph) going up, and once if a game that was 40%+ fades below 40%.
# First sighting just records the level (no ping), so a new week doesn't flood the channel.
R_STEPS, W_STEPS = (40, 50, 60, 70), (12, 15)
step = lambda v, steps: max([t for t in steps if (v or 0) >= t], default=0)
for key, x in NOW.items():
    kick = datetime.datetime.fromisoformat(x["kick"].replace("Z", "+00:00"))
    hrs = (kick - now).total_seconds() / 3600
    if not (48 < hrs <= 168) or x.get("roof") in ("dome", "closed") or x.get("rain") is None:
        continue
    s = ST.setdefault(key, {"kick": x["kick"]})
    rain = 0 if x.get("snow") else (x.get("rain") or 0); wind = x.get("wind") or 0
    rs, ws = step(rain, R_STEPS), step(wind, W_STEPS)
    if "e_rain" not in s:
        s["e_rain"], s["e_wind"], s["e_seen"] = rs, ws, [rain, wind]
        continue
    g = kal_game(x["home"], x["away"]); u = best_under(g, x.get("total"))
    px = f" Main total {x.get('total')}." if x.get("total") else ""
    lk = link(u[3]) if u else None
    when = f"kickoff <t:{int(kick.timestamp())}:f>"
    if rs > s["e_rain"] or ws > s["e_wind"]:
        was = s.get("e_seen") or [None, None]
        tier = strength({"rain": rain, "wind": wind})[0] or "WATCH"
        text = (f"📈 **Forecast getting worse ({tier}): {x['away']} @ {x['home']}** ({when}). Rain **{was[0]}% → {rain}%**, wind **{was[1]} → {wind} mph**.{px} "
                f"Still {round(hrs / 24, 1)} days out, so about 1 in 3 forecasts this early fade. Early buys get the best price; full alert comes at 48 hours if it holds.")
        post(text, f"📈 Forecast worse: {x['away']} @ {x['home']}", f"Rain {rain}%, wind {wind} mph", f"wxe{key}", lk)
        s["e_rain"], s["e_wind"] = max(rs, s["e_rain"]), max(ws, s["e_wind"])
    elif s["e_rain"] >= 40 and rs < 40 and not s.get("e_faded"):
        s["e_faded"] = now.isoformat(); s["e_rain"] = rs   # lower the bar so a comeback pings again
        text = (f"📉 **Forecast fading: {x['away']} @ {x['home']}** ({when}). Rain down to **{rain}%** (wind {wind} mph). "
                f"Don't add to an early under here. If you already bought it, hold; it can still come back before kickoff.")
        post(text, f"📉 Forecast fading: {x['away']} @ {x['home']}", f"Rain {rain}%, wind {wind} mph", f"wxe{key}", lk)
    if rs >= 40:
        s.pop("e_faded", None)
    s["e_seen"] = [rain, wind]

# ---------- price moves on the game-total under after the alert ----------
for key, x in NOW.items():
    s = ST.get(key) or {}
    kick = datetime.datetime.fromisoformat(x["kick"].replace("Z", "+00:00"))
    if not (s.get("alerted") and x["qual"]) or kick <= now:
        continue
    u = best_under(kal_game(x["home"], x["away"]), x.get("total"))
    if not u or not u[2]:
        continue
    c = round(100 * u[2]); s.setdefault("px0", c); base = s.get("px_last", s["px0"])
    if abs(c - base) >= 4:
        s["px_last"] = c
        if c > MAX_PRICE:
            msg = f"📈 **{x['away']} @ {x['home']} under {u[0]:g} is up to {c}¢**, past the 67¢ max. Don't buy more; if you already have it, hold."
        elif c > base:
            msg = f"📈 **{x['away']} @ {x['home']} under {u[0]:g} moved up to {c}¢** (was {base}¢). Still OK to buy up to 67¢, limit at {c - 1}¢."
        else:
            msg = f"📉 **{x['away']} @ {x['home']} under {u[0]:g} dropped to {c}¢** (was {base}¢). Cheaper now if you haven't bought it, limit at {c - 1}¢."
        post(msg + f" 👉 [Open on Kalshi]({link(u[3])})", f"Price move: {x['away']} @ {x['home']}", msg.replace("**", ""), f"wxpx{key}", link(u[3]))

# ---------- rain QB props (research/rain_props, Dec 2026) ----------
# Kalshi 2025-26, forecast known before the game, bought 3 to 24h before kickoff, taker fees in:
#   A) pass TDs UNDER on the rung costing 50 to 70c (usually under 1.5), rain forecast 60%+: 82% won, +29% (n=28; 70%+ rain: +46%)
#   B) pass yds UNDER on the rung nearest 50c, rain forecast 70%+ ONLY: 72% won, +47% (n=18); weaker forecasts or earlier: no edge
# Small samples, and it's the same storm as the game-total under, so size each game about one unit in total.
PROPS = KAL.get("props") or {}
# Alex doesn't bet unders against his own fantasy guys: skip anyone on his roster in a league where he can still win
MINE = set()
for _lp in (ROOT / "docs" / "data").glob("*/latest.json"):
    try:
        _ld = json.loads(_lp.read_text())
        _me = next((t for t in _ld.get("league") or [] if t.get("me")), {})
        if (_me.get("champ_pct") or 0) > 0:
            MINE |= {p["player"] for p in _ld.get("my_players") or []}
    except Exception:
        pass


def game_props(x):
    g = kal_game(x["home"], x["away"])   # Kalshi's own team codes (JAC not JAX, etc.) live on the game's ev
    return [v for v in PROPS.values() if g and g.get("ev") and v.get("ev") == g["ev"]]


def prop_picks(x):
    rain = x.get("rain") or 0
    picks = []
    for v in game_props(x):
        if v.get("name") in MINE:
            continue
        td = [q for q in v.get("Pass TDs") or [] if q.get("no_ask") and 0.50 <= q["no_ask"] <= 0.70]
        if td and rain >= 60:
            q = min(td, key=lambda q: abs(q["no_ask"] - 0.60))
            picks.append(("A", v["name"], f"pass TDs under {q['strike']:g}", round(100 * q["no_ask"]), 70, q.get("ticker")))
        yd = [q for q in v.get("Pass yds") or [] if q.get("ask") and q.get("bid") and q.get("no_ask")]
        if yd and rain >= 70:
            q = min(yd, key=lambda q: abs((q["bid"] + q["ask"]) / 2 - 0.5))
            if q["no_ask"] <= 0.60:
                picks.append(("B", v["name"], f"pass yds under {q['strike']:g}", round(100 * q["no_ask"]), 60, q.get("ticker")))
    return picks


for key, x in NOW.items():
    kick = datetime.datetime.fromisoformat(x["kick"].replace("Z", "+00:00"))
    hrs = (kick - now).total_seconds() / 3600
    if not (3 <= hrs <= 24) or x.get("snow") or not x.get("outdoor"):
        continue
    s = ST.setdefault(key, {"kick": x["kick"]}); ps = s.setdefault("props", {})
    picks = prop_picks(x)
    new = [p for p in picks if p[2] + p[1] not in ps]
    moved = []
    for p in picks:
        k_ = p[2] + p[1]
        if k_ in ps and abs(p[3] - ps[k_]) >= 4:
            moved.append((p, ps[k_]))
    if new:
        lines = [f"• **{n}** {m} at **{c}¢** (limit {c - 1}¢, don't pay over {mx}¢) [open]({link(t)})" for _, n, m, c, mx, t in new]
        text = (f"🌧️🏈 **Rain QB props are on: {x['away']} @ {x['home']}** ({x.get('rain')}% rain, kickoff <t:{int(kick.timestamp())}:f>)\n"
                + "\n".join(lines) +
                "\nBacktest (small samples): pass TDs under +29%, pass yds under +47% when rain is 70%+. Same storm as the game under, so keep this game to about 1 unit total; $5 to $10 each.")
        post(text, f"🌧️ Rain QB props: {x['away']} @ {x['home']}", "; ".join(f"{n} {m} {c}¢" for _, n, m, c, _, _ in new), f"wxp{key}", link(new[0][5]))
        for p in new:
            ps[p[2] + p[1]] = p[3]
    for p, old in moved:
        _, n, m, c, mx, t = p
        ps[m + n] = c
        msg = (f"📈 **{n} {m}** is up to {c}¢ (was {old}¢), past {mx}¢: skip it." if c > mx else
               f"{'📈' if c > old else '📉'} **{n} {m}** moved to {c}¢ (was {old}¢). Still fine up to {mx}¢, limit {c - 1}¢.")
        post(msg + f" [open]({link(t)})", f"Prop price move: {n}", msg.replace("**", ""), f"wxpm{key}{n}", link(t))
    # a game that drops below the rain bar after props were sent: say so once
    if ps and (x.get("rain") or 0) < 60 and not s.get("props_off"):
        s["props_off"] = now.isoformat()
        post(f"☀️ **{x['away']} @ {x['home']} rain dropped to {x.get('rain') or 0}%**, so the rain QB props no longer qualify. Don't add more; hold what you have.",
             f"Rain props off: {x['away']} @ {x['home']}", "Rain dropped below 60%. Hold, don't add.", f"wxpo{key}", None)

# forget games that finished more than 2 days ago
for k in [k for k, v in ST.items() if (now - datetime.datetime.fromisoformat(v["kick"].replace("Z", "+00:00"))).days > 2]:
    ST.pop(k)
(D / "wx_watch.json").write_text(json.dumps(ST, separators=(",", ":")))
print(f"wx_alerts: {len(NOW)} games, {sum(1 for v in NOW.values() if v['qual'])} qualify")
