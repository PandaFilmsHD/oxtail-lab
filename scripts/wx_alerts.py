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
    if x["qual"] and not s.get("alerted") and hrs <= 48:
        s["alerted"] = now.isoformat(); s["why"] = why(x)
        if u and u[2] and u[2] * 100 <= MAX_PRICE:
            strike, nb, na, tk = u
            lim = max(int(round(100 * na)) - 1, int(round(100 * (nb or 0))))
            text = (f"🌧️ **Weather under is on: {x['away']} @ {x['home']}** ({why(x)} forecast, kickoff <t:{int(kick.timestamp())}:f>)\n"
                    f"Buy **under {strike:g}** (NO) with a **limit at {lim}¢** (ask {round(100 * na)}¢). Total is {x.get('total')}; this rung is ~3 pts above it.\n"
                    f"Bad weather unders made +16% on Kalshi (rain +26%), bought 1 to 2 days out off the forecast (+17%). 👉 [Open on Kalshi]({link(tk)})")
            post(text, f"🌧️ Weather under: {x['away']} @ {x['home']}", f"{why(x)}. Under {strike:g} limit {lim}¢", f"wx{key}", link(tk))
        else:
            text = (f"🌧️ **Weather under watch: {x['away']} @ {x['home']}** ({why(x)} forecast, kickoff <t:{int(kick.timestamp())}:f>). "
                    f"No Kalshi under at 67¢ or less yet; I'll keep checking.")
            post(text, f"🌧️ Weather watch: {x['away']} @ {x['home']}", why(x), f"wx{key}", None)
            s["alerted"] = None; s["watching"] = now.isoformat()   # alert again once a buyable under shows up
        s["qual"] = True
    elif x["qual"]:
        s["qual"] = True
    elif s.get("qual") and not x["qual"] and hrs > 0.5 and not s.get("cleared"):
        s["cleared"] = now.isoformat(); s["qual"] = False
        sell = f" The under is bid about **{round(100 * u[1])}¢** right now if you want out." if u and u[1] else ""
        reason = "turned to snow (snow games go OVER)" if x.get("snow") else f"cleared (now wind {x.get('wind')} mph, {x.get('rain') or 0}% rain)"
        text = (f"☀️ **Forecast {reason}: {x['away']} @ {x['home']}**. The weather under no longer qualifies, so don't add to it. "
                f"If you already bought it, just HOLD: once a forecast clears the bet is about a coin flip, and selling costs you the spread (about 7 to 9% in tests).")
        post(text, f"☀️ Forecast cleared: {x['away']} @ {x['home']}", f"Weather under no longer qualifies.{sell.replace('**', '')}", f"wx{key}", link(u[3]) if u else None)

# forget games that finished more than 2 days ago
for k in [k for k, v in ST.items() if (now - datetime.datetime.fromisoformat(v["kick"].replace("Z", "+00:00"))).days > 2]:
    ST.pop(k)
(D / "wx_watch.json").write_text(json.dumps(ST, separators=(",", ":")))
print(f"wx_alerts: {len(NOW)} games, {sum(1 for v in NOW.values() if v['qual'])} qualify")
