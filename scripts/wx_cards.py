"""Shareable dark-mode weather graphics (Instagram size, 1080 wide).
Writes 4 PNGs to docs/cards/:
  weather_games.png  - this week's weather-game under picks, one row per game
  weather_edges.png  - why weather matters, 3 audited facts
  qb_weather.png     - QBs in this week's rain games: pass yds/game normal vs bad weather
  rb_weather.png     - main RBs in this week's rain games: carries/game normal vs bad weather
Run: python scripts/wx_cards.py
"""
import datetime as dt, json, math, pathlib
from zoneinfo import ZoneInfo

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib import font_manager as fm
from matplotlib.patches import FancyBboxPatch, Rectangle

ROOT = pathlib.Path(__file__).resolve().parents[1]
OUT = ROOT / "docs" / "cards"
PT = ZoneInfo("America/Los_Angeles")
for f in pathlib.Path("/usr/share/fonts/opentype/inter").glob("Inter-*.otf"):
    fm.fontManager.addfont(str(f))
plt.rcParams["font.family"] = "Inter"

BG, PANEL, PANEL2, LINE = "#0d1117", "#161b22", "#1c232c", "#2d333b"
TXT, DIM, FAINT = "#e6edf3", "#8b949e", "#5c6570"
GREEN, RED, BLUE, PURPLE, BRAND = "#3fb950", "#f85149", "#58a6ff", "#bc8cff", "#f85149"
RAIN_BAND, WIND_BAND = "#16304f", "#2e2150"
W = 1080
M = 60                      # outer margin
MINUS = "−"

OUTPUTS = ["weather_games.png", "weather_edges.png", "qb_weather.png", "rb_weather.png"]
OLD = ["game_*.png", "qb_by_conditions.png", "rb_by_conditions.png", "rain_game_players.png"]

# player cards are info only: no player bet is labeled a pick (owner's no-bet list includes Swift, Stroud,
# Lawrence, Warren, Croskey-Merritt, Chase, Odunze, Hutchinson, Concepcion, Sampson)


def load(p, d=None):
    try:
        return json.loads(pathlib.Path(p).read_text())
    except Exception:
        return d


def sgn(v, d=0):
    s = f"{abs(v):.{d}f}"
    if float(s) == 0:
        return s
    return ("+" if v > 0 else MINUS if v < 0 else "") + s


# ---------------- drawing helpers (pixel coords, y grows downward) ----------------
class Card:
    def __init__(self, h):
        self.h = h
        self.fig = plt.figure(figsize=(W / 100, h / 100), dpi=100, facecolor=BG)
        self.ax = self.fig.add_axes([0, 0, 1, 1])
        self.ax.set_axis_off()
        self.ax.set_xlim(0, W)
        self.ax.set_ylim(h, 0)

    def t(self, x, y, s, size=16, color=TXT, weight="regular", ha="left", va="baseline", **k):
        return self.ax.text(x, y, s, fontsize=size, color=color, weight=weight, ha=ha, va=va, **k)

    def width(self, artist):
        r = self.fig.canvas.get_renderer()
        return artist.get_window_extent(renderer=r).width

    def box(self, x, y, w, h, fc=PANEL, ec="none", r=18, lw=1.2):
        self.ax.add_patch(FancyBboxPatch((x, y), w, h, boxstyle=f"round,pad=0,rounding_size={r}",
                                         fc=fc, ec=ec, lw=lw))

    def rect(self, x, y, w, h, fc):
        self.ax.add_patch(Rectangle((x, y), w, h, fc=fc, ec="none"))

    def line(self, x0, y0, x1, y1, color=LINE, lw=1.2):
        self.ax.plot([x0, x1], [y0, y1], color=color, lw=lw, solid_capstyle="butt")

    def brand(self):
        self.t(W - M, 62, "OXTAIL LAB", 13, BRAND, "black", ha="right")

    def footer(self, txt):
        y = self.h - 46
        self.line(M, y - 26, W - M, y - 26)
        self.t(M, y, txt, 11.5, FAINT)

    def save(self, name):
        fn = OUT / name
        self.fig.savefig(fn, facecolor=BG)
        plt.close(self.fig)
        return fn


def header(c, kicker, l1, l2, sub, kcolor=BLUE):
    c.brand()
    c.t(M, 62, kicker, 14, kcolor, "bold")
    c.t(M, 140, l1, 44, TXT, "black")
    if l2:
        c.t(M, 205, l2, 44, GREEN, "black")
    y = 255 if l2 else 190
    c.t(M, y, sub, 17, DIM)
    return y


def _z(p):
    lo, hi = -6.0, 6.0
    for _ in range(80):
        m = (lo + hi) / 2
        if 0.5 * (1 + math.erf(m / math.sqrt(2))) < p:
            lo = m
        else:
            hi = m
    return (lo + hi) / 2


def _cdf(x):
    return 0.5 * (1 + math.erf(x / math.sqrt(2)))


def under_curve(g, b_line, b_p):
    """P(under L) for any line: normal fit through the sims' under % at the Vegas total and at the model's pick line"""
    Lv, pv = g["total"], (100 - g["sim"]["over"]) / 100
    Lb, pb = b_line, b_p / 100
    sd = (Lb - Lv) / (_z(pb) - _z(pv)) if Lb != Lv and abs(_z(pb) - _z(pv)) > 1e-6 else 13.0
    if not 6 <= sd <= 22:
        sd = 13.0
    mu = Lv - sd * _z(pv)
    return lambda L: _cdf((L - mu) / sd)


CAP = 0.60          # "bet it up to" price must be -150 or better: our chance minus a 5-pt cushion <= 60%


# ---------------- 1. this week's weather games ----------------
def games_card(P, WX, A):
    buys = [b for b in (P.get("kalshi", {}).get("buys") or []) if b.get("angle")]
    rows = []
    for g in P.get("games", []):
        if g.get("started"):
            continue
        picks = [b for b in buys if b.get("home") == g["home"] and b.get("away") == g["away"]]
        if not picks:
            continue
        b = max(picks, key=lambda x: x.get("ev") or 0)
        w = WX.get(f"{g['away']}@{g['home']}") or {}
        gw = g.get("weather") or {}
        rain = w.get("rain") if w.get("rain") is not None else gw.get("rain", 0)
        wind = w.get("wind") if w.get("wind") is not None else gw.get("wind", 0)
        kick = dt.datetime.fromisoformat(g["kick"].replace("Z", "+00:00")).astimezone(PT)
        bl = float(b["label"].rsplit(" ", 1)[1])
        f = under_curve(g, bl, b["p"])
        pv = (100 - g["sim"]["over"]) / 100
        alt = None
        L = g["total"] + 1
        while L <= g["total"] + 4.01:
            if f(L) - 0.05 <= CAP:
                alt = (L, f(L))
            L += 1
        rows.append(dict(g=g, b=b, rain=rain or 0, wind=wind or 0, kick=kick, line=g["total"], p=100 * pv,
                         alt=alt, cost=b["cost"]))
    if not rows:
        return None
    rows.sort(key=lambda r: (r["kick"], -r["p"]))
    n = len(rows)
    rh, gap = 150, 14
    top = 322
    h = max(1350, top + n * (rh + gap) + 300)
    c = Card(h)
    days = sorted({r["kick"].strftime("%a %b %-d") for r in rows})
    nword = {1: "One", 2: "Two", 3: "Three", 4: "Four", 5: "Five", 6: "Six"}.get(n, str(n))
    allrain = all(r["rain"] >= 40 for r in rows)
    kind = "rain" if allrain else "weather"
    header(c, f"THIS WEEK'S WEATHER GAMES  ·  {' / '.join(days).upper()}",
           f"{nword} {kind} game{'s' if n > 1 else ''}.", f"We like the under in {'all ' + str(n) if n > 1 else 'it'}.",
           "Bad weather makes scoring harder, so fewer total points.")

    # column labels
    yl = top - 22
    c.t(M + 28, yl, "GAME & FORECAST", 11.5, FAINT, "bold")
    c.t(560, yl, "OUR PICK", 11.5, FAINT, "bold")
    c.t(W - M - 28, yl, "OUR MODEL", 11.5, FAINT, "bold", ha="right")
    for i, r in enumerate(rows):
        y = top + i * (rh + gap)
        g = r["g"]
        c.box(M, y, W - 2 * M, rh, fc=PANEL)
        c.rect(M, y + 22, 5, rh - 44, GREEN)
        x = M + 28
        c.t(x, y + 58, f"{g['away']} @ {g['home']}", 34, TXT, "black")
        c.t(x, y + 90, f"{r['kick']:%a %-I:%M %p} PT", 14.5, DIM)
        # weather chips
        cx = x
        for lab, on, col in [(f"RAIN {r['rain']:.0f}%", r["rain"] >= 40, BLUE),
                             (f"WIND {r['wind']:.0f} MPH", r["wind"] >= 10, PURPLE)]:
            if not on:
                continue
            wd = 22 + len(lab) * 11.2
            c.box(cx, y + 104, wd, 32, fc=col + "26", ec=col, r=17, lw=1.2)
            c.t(cx + wd / 2, y + 120, lab, 12.5, col, "bold", ha="center", va="center")
            cx += wd + 10
        # pick at the Vegas line + one alt line if it's still -150 or better
        bx1 = W - M - 28
        c.t(560, y + 62, f"UNDER {r['line']:g}", 30, GREEN, "black")
        c.t(560, y + 94, "the Vegas line", 13, DIM)
        c.t(bx1, y + 62, f"{r['p']:.0f}%", 30, TXT, "black", ha="right")
        c.t(bx1, y + 94, f"bet it up to {american(r['p'] / 100 - 0.05)}", 14.5, TXT, "bold", ha="right")
        if r["alt"]:
            L, pa = r["alt"]
            c.box(560, y + 108, bx1 - 560, 30, fc=GREEN + "1f", r=10)
            c.t(574, y + 124, "ALT", 11.5, GREEN, "black", va="center")
            c.t(612, y + 124, f"Under {L:g}", 14, TXT, "bold", va="center")
            c.t(bx1 - 12, y + 124, f"{100 * pa:.0f}%  ·  up to {american(pa - 0.05)}", 14, TXT, "bold", ha="right", va="center")

    # how to read + how it works
    y = top + n * (rh + gap) + 10
    r0 = rows[0]
    up = (A.get("under_pct") or {}).get("rain")
    a = c.t(M, y + 10, "How to read it:", 14, TXT, "bold")
    c.t(M + c.width(a) + 8, y + 10, f"{r0['p']:.0f}% = our model hits the under {r0['p']:.0f}% of the time. Bet it at "
                         f"the listed odds or better.", 14, DIM)
    c.t(M, y + 36, (f"ALT = a higher line for safer odds, still -150 or better. History: {up:.0f}% of rain games since 2009 went under." if up else
                    "The bigger the %, the stronger the play."), 14, DIM)
    y += 66
    c.box(M, y, W - 2 * M, 150, fc=PANEL2)
    c.t(M + 28, y + 42, "HOW WE PICK", 12, BLUE, "bold")
    c.t(M + 28, y + 80, "Our model plays out every game 50,000 times from real NFL results + the forecast.", 16, TXT)
    lead = A.get("bars_lead") or []
    best = max(lead, key=lambda r: r[1]) if lead else None
    note = A.get("note_lead", "")
    won = f", won {note.split('won ')[1].split('%')[0]}%" if "won " in note else ""
    if best:
        a = c.t(M + 28, y + 122, f"{sgn(best[1])}%", 26, GREEN, "black")
        c.t(M + 28 + c.width(a) + 12, y + 120,
            f"profit in our backtest: {best[2]} bets bought {best[0]}{won}.", 16, TXT)
    c.footer("Backtest on real Kalshi prices 2025-26, fee included  ·  forecast as of "
             f"{dt.datetime.now(PT):%b %-d}  ·  not financial advice")
    return c.save("weather_games.png")


# ---------------- 2. why weather matters ----------------
def edges_card(A, AU):
    cond = {r[0]: r for r in A.get("bars_cond", [])}
    lead = A.get("bars_lead", [])
    pos = {r[0]: r for r in A.get("bars_pos", [])}
    ctrl_n = None
    try:
        ctrl = AU["chart_data"]["kalshi_under_roi_by_lead"]["control"]
        ctrl_n = int(ctrl.split("n=")[1].split(")")[0])
    except Exception:
        for v in (AU or {}).get("chart_data", {}).values():
            if isinstance(v, dict) and "control" in v:
                try:
                    ctrl_n = int(v["control"].split("n=")[1].split(")")[0])
                except Exception:
                    pass
    c = Card(1350)
    header(c, "WHY WEATHER MATTERS", "Rain games go under.", "Here's the proof.",
           "Green = good for the under bettor.  Red = bad.")

    # --- fact 1: profit by forecast
    y = 310
    c.box(M, y, W - 2 * M, 370, fc=PANEL)
    c.t(M + 30, y + 52, "Profit per $100 bet on the under (Kalshi)", 21, TXT, "black")
    c.t(M + 30, y + 82, "Real Kalshi prices, 2025-26, bought 2 days before kickoff, fee included", 13.5, DIM)
    bars = [("Rain in the forecast", cond.get("Any rain in forecast")),
            ("Wind 10+ mph, no rain", cond.get("Wind 10+ only")),
            ("No bad weather", cond.get("Unders with NO weather"))]
    zero = 560
    scale = 300 / 30
    for i, (lab, r) in enumerate(bars):
        if not r:
            continue
        v, nb = r[1], r[2] if r[2] is not None else ctrl_n
        yy = y + 140 + i * 74
        c.t(M + 30, yy + 8, lab, 18, TXT, "bold", va="center")
        c.t(M + 30, yy + 34, f"{nb} bets" if nb else "", 12, FAINT, va="center")
        col = GREEN if v > 0 else RED
        bw = abs(v) * scale
        c.box(zero if v > 0 else zero - bw, yy - 10, bw, 34, fc=col, r=6)
        txt = f"{'+' if v > 0 else MINUS}${abs(v):.0f}"
        if v > 0:
            c.t(zero + bw + 14, yy + 8, txt, 22, col, "black", va="center")
        else:
            c.t(zero - bw - 14, yy + 8, txt, 22, col, "black", va="center", ha="right")
    c.line(zero, y + 112, zero, y + 340, DIM, 1.2)

    # --- fact 2: QB tiles
    y = 710
    tw = (W - 2 * M - 24) / 2
    qy, qt = pos.get("QB pass yards"), pos.get("QB pass TDs")
    for i, (r, big_lab) in enumerate([(qy, "QB passing yards"), (qt, "QB passing TDs")]):
        if not r:
            continue
        x = M + i * (tw + 24)
        c.box(x, y, tw, 230, fc=PANEL)
        c.t(x + 30, y + 52, "IN RAIN", 12, BLUE, "bold")
        c.t(x + 30, y + 138, f"{sgn(r[1])}%", 64, GREEN, "black")
        c.t(x + 30, y + 180, big_lab, 19, TXT, "bold")
        c.t(x + 30, y + 206, f"vs dry games  ·  {r[2]} rain games, 2009-25", 12.5, DIM)

    # --- fact 3: timing
    y = 970
    c.box(M, y, W - 2 * M, 240, fc=PANEL)
    best = max(lead, key=lambda r: r[1]) if lead else None
    if best:
        c.t(M + 30, y + 52, "TIMING", 12, BLUE, "bold")
        c.t(M + 30, y + 104, f"Buy {best[0].replace(' out', '')} early", 30, TXT, "black")
        hit = None
        try:
            hit = next(r["hit"] for r in AU["chart_data"]["kalshi_under_roi_by_lead"]["rows"]
                       if f"{r['days']} day" in best[0])
        except Exception:
            note = A.get("note_lead", "")
            if "won " in note:
                hit = float(note.split("won ")[1].split("%")[0])
        c.t(M + 30, y + 146, f"{sgn(best[1])}% profit on {best[2]} bets", 17, GREEN, "bold")
        if hit:
            c.t(M + 30, y + 174, f"won {hit:.0f}% of them", 17, TXT)
        c.t(M + 30, y + 210, "Prices catch up to the forecast by game day.", 13.5, DIM)
        # mini bars
        x0, bwid, bgap, base = 590, 52, 16, y + 170
        mx = max(r[1] for r in lead)
        for i, r in enumerate(lead):
            hh = 110 * r[1] / mx
            xx = x0 + i * (bwid + bgap)
            on = r is best
            c.box(xx, base - hh, bwid, hh, fc=GREEN if on else "#2f5f3a", r=5)
            c.t(xx + bwid / 2, base - hh - 10, f"+{r[1]:.0f}", 12.5, TXT if on else DIM, "bold", ha="center")
            c.t(xx + bwid / 2, base + 24, r[0].split()[0], 13, TXT if on else DIM, "bold", ha="center")
        c.t(x0 + (len(lead) * (bwid + bgap) - bgap) / 2, base + 44, "days before kickoff", 11.5, FAINT, ha="center")
    c.footer("Kalshi 2025-26, fee included, forecast weather only  ·  QB stats 2009-25  ·  not financial advice")
    return c.save("weather_edges.png")


# ---------------- 3/4. QBs / RBs in this week's weather games ----------------
POS = {
    "QB": dict(stat="passing_yards", sub="passing_tds", unit="yds", sub_unit="TD", file="qb_weather.png",
               kicker="THIS WEEK'S RAIN GAMES  \u00b7  QUARTERBACKS", col="PASS YARDS PER GAME", fmt="{:.0f}", sub_fmt="{:.1f}"),
    "RB": dict(stat="carries", sub="rushing_yards", unit="car", sub_unit="rush yds", file="rb_weather.png",
               kicker="THIS WEEK'S RAIN GAMES  \u00b7  RUNNING BACKS", col="CARRIES PER GAME", fmt="{:.1f}", sub_fmt="{:.0f}"),
}
MIN_BAD = 4


def american(p):
    """win chance (0-1) -> American odds string"""
    p = min(max(p, 0.01), 0.99)
    return f"-{round(100 * p / (1 - p))}" if p >= 0.5 else f"+{round(100 * (1 - p) / p)}"


def wx_players(PW, WX, pos):
    """players in this week's rain/wind games (no snow games). QBs: all. RBs: top 1-2 per team."""
    def live(game):
        w = WX.get(game) or (PW.get("players") and next((x["wx_now"] for x in PW["players"] if x["game"] == game), {}))
        return w and w.get("qual") and not w.get("snow") and ((w.get("rain") or 0) >= 40 or (w.get("wind") or 0) >= 15)
    ps = [x for x in PW.get("players", []) if x["pos"] == pos and live(x["game"])]
    if pos == "RB":
        out = []
        for team in dict.fromkeys(x["team"] for x in ps):
            tm = [x for x in ps if x["team"] == team and x.get("normal")]
            tm.sort(key=lambda x: (-((x.get("proj_week13") or {}).get("rush_att") or 0), -(x.get("usage_last4") or 0)))
            out += tm[:1] + [x for x in tm[1:2] if ((x.get("proj_week13") or {}).get("rush_att") or 0) >= 8]
        ps = out
    order = {g: i for i, g in enumerate(sorted({x["game"] for x in ps},
                                               key=lambda g: ((WX.get(g) or {}).get("kick", ""), g)))}
    ps.sort(key=lambda x: (order[x["game"]], x["team"] != x["game"].split("@")[0]))
    return ps


def pos_card(PW, WX, A, pos):
    cfg = POS[pos]
    ps = wx_players(PW, WX, pos)
    if not ps:
        return None
    lgb = (PW.get("league_pos_change_pct") or {}).get(pos, {})
    fp = {r[0]: r for r in A.get("bars_pos", [])}
    rh = 84 if len(ps) <= 9 else 62
    body_h = len(ps) * rh
    h = max(1350, 438 + body_h + 175)
    c = Card(h)
    if pos == "QB":
        yd, td = fp.get("QB pass yards"), fp.get("QB pass TDs")
        l1, l2 = f"Rain cuts QB passing yards", f"{abs(yd[1]):.0f}% and TDs {abs(td[1]):.0f}%."
        sub = f"That's why we lean unders on QBs in the rain. ({yd[2]} rain games since 2009)"
    else:
        rc = fp.get("RB carries")
        l1, l2 = "Rain barely changes carries.", "Role does."
        sub = f"League avg in rain is only {sgn(rc[1])}% carries. Our model goes by each back's current role."
    header(c, cfg["kicker"], l1, l2, sub)

    # legend
    ly = 312
    if pos == "QB":
        items = [("fewer yards (good for unders)", GREEN), ("more yards", RED)]
    else:
        items = [("more carries in bad weather", GREEN), ("fewer carries", RED)]
    items.append((f"under {MIN_BAD} bad-weather games, league avg shown", FAINT))
    lx = M
    for txt, col in items:
        c.box(lx, ly - 8, 16, 16, fc=col, r=4)
        a = c.t(lx + 24, ly, txt, 12.5, DIM, va="center")
        lx += 24 + c.width(a) + 26

    # columns
    xN, xB0, xB1, xC = 415, 474, 630, 762
    xM0, xM1 = 790, W - M
    xM = (xM0 + xM1) / 2
    xB = (xB0 + xB1) / 2
    yh = 360
    c.t(M, yh + 50, "PLAYER", 12, FAINT, "bold")
    c.t(xN, yh + 28, "NORMAL", 14, TXT, "black", ha="center")
    c.t(xN, yh + 50, "career, dry", 11, DIM, ha="center")
    c.box(xB0, yh, xB1 - xB0, 66, fc=RAIN_BAND, r=12)
    c.t(xB, yh + 28, "BAD WEATHER", 14, BLUE, "black", ha="center")
    c.t(xB, yh + 50, "career, rain/wind", 11, DIM, ha="center")
    c.t(xC, yh + 28, "CHANGE", 14, TXT, "black", ha="right")
    c.t(xC, yh + 50, "bad vs normal", 11, DIM, ha="right")
    c.box(xM0, yh, xM1 - xM0, 66, fc=GREEN + "30", r=12)
    c.t(xM, yh + 28, "OUR MODEL", 14, GREEN, "black", ha="center")
    c.t(xM, yh + 50, "predicts this week", 11, DIM, ha="center")
    body_top = yh + 78
    c.box(xB0, body_top, xB1 - xB0, body_h + 8, fc=RAIN_BAND + "55", r=12)
    c.box(xM0, body_top, xM1 - xM0, body_h + 8, fc=GREEN + "14", r=12)

    st, sb = cfg["stat"], cfg["sub"]
    prev = None
    for i, x in enumerate(ps):
        y = body_top + 4 + i * rh + rh / 2
        if prev and x["game"] != prev:
            c.line(M, y - rh / 2, W - M, y - rh / 2, LINE)
        prev = x["game"]
        small = (x.get("n_bad") or 0) < MIN_BAD
        nc = DIM if small else TXT
        pj = x.get("proj_week13") or {}
        mk, ms = ("pass_yds", "pass_tds") if pos == "QB" else ("rush_att", "rush_yds")
        if pj.get(mk) is not None:
            c.t(xM, y - 6, cfg["fmt"].format(pj[mk]), 22, GREEN, "black", ha="center", va="center")
            if pj.get(ms) is not None:
                c.t(xM, y + 18, (f"{pj[ms]:.1f} TD" if pos == "QB" else f"{pj[ms]:.0f} yds"), 11.5, DIM, ha="center", va="center")
        else:
            c.t(xM, y, "—", 18, FAINT, ha="center", va="center")
        w = (WX.get(x["game"]) or x.get("wx_now") or {})
        tag = f"RAIN {w.get('rain', 0):.0f}%" if (w.get("rain") or 0) >= 40 else f"WIND {w.get('wind', 0):.0f}"
        c.t(M, y - 8, x["name"], 19 if rh > 70 else 18, nc, "bold", va="center")
        c.t(M, y + 16, f"{x['team']} vs {x['opp']}  ·  {tag}",
            11.5, DIM if not small else FAINT, va="center")
        nv, bv = (x.get("normal") or {}).get(st), (x.get("bad") or {}).get(st)
        ns, bs = (x.get("normal") or {}).get(sb), (x.get("bad") or {}).get(sb)
        if nv is not None:
            c.t(xN, y - 6, cfg["fmt"].format(nv), 22, nc, "bold", ha="center", va="center")
            if ns is not None:
                c.t(xN, y + 18, f"{cfg['sub_fmt'].format(ns)} {cfg['sub_unit'].replace('rush ', '')}", 11.5, DIM, ha="center", va="center")
        if small:
            c.t(xB, y - 6, "few games", 15, FAINT, "bold", ha="center", va="center")
            c.t(xB, y + 18, f"only {x.get('n_bad', 0)}", 11.5, FAINT, ha="center", va="center")
            lv = lgb.get(st)
            c.t(xC, y - 6, f"{sgn(lv)}%" if lv is not None else "", 22, FAINT, "black", ha="right", va="center")
            c.t(xC, y + 18, "league avg", 11.5, FAINT, ha="right", va="center")
            continue
        if bv is not None:
            c.t(xB, y - 6, cfg["fmt"].format(bv), 22, TXT, "black", ha="center", va="center")
            if bs is not None:
                c.t(xB, y + 18, f"{cfg['sub_fmt'].format(bs)} {cfg['sub_unit'].replace('rush ', '')} · {x.get('n_bad', 0)} gms", 11.5, DIM, ha="center", va="center")
        ch = (x.get("change_pct") or {}).get(st)
        if ch is not None:
            good = ch <= -5 if pos == "QB" else ch >= 5
            bad = ch >= 5 if pos == "QB" else ch <= -5
            col = GREEN if good else RED if bad else TXT
            c.t(xC, y - 6, f"{sgn(ch)}%", 24, col, "black", ha="right", va="center")
        cs = (x.get("change_pct") or {}).get(sb)
        if cs is not None:
            c.t(xC, y + 18, f"{cfg['sub_unit'] + 's' if pos == 'QB' else cfg['sub_unit']} {sgn(cs)}%", 11.5, DIM,
                ha="right", va="center")

    y = body_top + body_h + 50
    if pos == "QB":
        lt = (f"League in bad weather (rain or 15+ wind, 2016-26): pass yds {sgn(lgb.get('passing_yards', 0), 1)}%, "
              f"pass TDs {sgn(lgb.get('passing_tds', 0), 1)}%, {lgb.get('n_player_games', '?')} QB games.")
    else:
        lt = (f"League in bad weather (rain or 15+ wind, 2016-26): carries {sgn(lgb.get('carries', 0), 1)}%, "
              f"rush yds {sgn(lgb.get('rushing_yards', 0), 1)}%, {lgb.get('n_player_games', '?')} RB games.")
    c.t(M, y, lt, 12.5, DIM)
    c.t(M, y + 26, "Our model: usage + Vegas line + forecast, played out 50,000 times. Career games since 2016. Info only.",
        12.5, DIM)
    c.footer("nflverse 2016-26 (thru wk 12)  ·  headline: rain games 2009-25  ·  not financial advice")
    return c.save(cfg["file"])


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    for pat in OLD:
        for f in OUT.glob(pat):
            f.unlink()
    P = load(ROOT / "docs" / "data" / "props_lab.json", {})
    WX = (load(ROOT / "data" / "wx_now.json", {}) or {}).get("games", {})
    A = load(ROOT / "research" / "charts" / "facts.json", {})
    AU = load(ROOT / "research" / "charts" / "audit.json", {})
    made = [games_card(P, WX, A)]
    if A.get("bars_cond"):
        made.append(edges_card(A, AU))
    PW = load(ROOT / "research" / "charts" / "player_wx.json", {})
    for pos in ("QB", "RB"):
        made.append(pos_card(PW, WX, A, pos))
    print("\n".join(str(m) for m in made if m))


if __name__ == "__main__":
    main()
