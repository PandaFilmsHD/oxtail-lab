"""Shareable dark-mode graphics for weather games and the weather edges.
Writes PNGs to docs/cards/.  Run: python scripts/wx_cards.py
"""
import datetime as dt, json, math, pathlib, statistics
from zoneinfo import ZoneInfo

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib import font_manager as fm
from matplotlib.patches import FancyBboxPatch

ROOT = pathlib.Path(__file__).resolve().parents[1]
OUT = ROOT / "docs" / "cards"
PT = ZoneInfo("America/Los_Angeles")
for f in pathlib.Path("/usr/share/fonts/opentype/inter").glob("Inter*.otf"):
    fm.fontManager.addfont(str(f))
plt.rcParams["font.family"] = "Inter"

BG, PANEL, LINE = "#0d1117", "#161b22", "#30363d"
TXT, DIM = "#e6edf3", "#8b949e"
GREEN, RED, BLUE, GOLD = "#3fb950", "#f85149", "#58a6ff", "#d29922"
NAMES = {"CHI": "Soldier Field", "CLE": "Huntington Bank Field", "PIT": "Acrisure Stadium", "TEN": "Nissan Stadium",
         "DEN": "Empower Field", "NYG": "MetLife Stadium", "TB": "Raymond James", "NE": "Gillette Stadium", "SEA": "Lumen Field",
         "BUF": "Highmark Stadium", "GB": "Lambeau Field", "KC": "Arrowhead", "PHI": "Lincoln Financial", "BAL": "M&T Bank Stadium",
         "WAS": "Northwest Stadium", "NYJ": "MetLife Stadium", "CIN": "Paycor Stadium", "JAX": "EverBank Stadium",
         "CAR": "Bank of America Stadium", "MIA": "Hard Rock Stadium", "SF": "Levi's Stadium"}


def load(p, d=None):
    try:
        return json.loads(pathlib.Path(p).read_text())
    except Exception:
        return d


def z_of(p):
    """inverse normal cdf (Acklam-ish via bisection, plenty for a chart)"""
    lo, hi = -6.0, 6.0
    for _ in range(80):
        m = (lo + hi) / 2
        if 0.5 * (1 + math.erf(m / math.sqrt(2))) < p:
            lo = m
        else:
            hi = m
    return (lo + hi) / 2


def box(ax, x, y, w, h, fc=PANEL, ec=LINE, r=0.012):
    ax.add_patch(FancyBboxPatch((x, y), w, h, boxstyle=f"round,pad=0,rounding_size={r}", fc=fc, ec=ec, lw=1.2,
                                transform=ax.transAxes))


def canvas(h=13.5):
    fig = plt.figure(figsize=(10.8, h), dpi=100, facecolor=BG)
    ax = fig.add_axes([0, 0, 1, 1]); ax.set_axis_off(); ax.set_xlim(0, 1); ax.set_ylim(0, 1)
    return fig, ax


def footer(ax, txt):
    ax.plot([0.05, 0.95], [0.045, 0.045], color=LINE, lw=1, transform=ax.transAxes)
    ax.text(0.05, 0.022, "OXTAIL LAB", color=RED, fontsize=13, weight="black", transform=ax.transAxes, va="center")
    ax.text(0.95, 0.022, txt, color=DIM, fontsize=11, ha="right", transform=ax.transAxes, va="center")


# ---------------- game card ----------------
def game_card(g, pick, wx, fx):
    fig, ax = canvas()
    home, away = g["home"], g["away"]
    kick = dt.datetime.fromisoformat(g["kick"].replace("Z", "+00:00")).astimezone(PT)
    line = float(pick["label"].rsplit(" ", 1)[1])
    p = pick["p"] / 100
    price = pick["cost"]
    fee = pick.get("fee", 0)
    sim = g["sim"]

    ax.text(0.05, 0.95, f"{away} @ {home}", color=TXT, fontsize=50, weight="black", va="top")
    ax.text(0.05, 0.885, f"{kick:%a %b %-d} · {kick:%-I:%M %p} PT · {NAMES.get(home, home)}", color=DIM, fontsize=16, va="top")
    ax.text(0.95, 0.95, "WEATHER\nGAME", color=BLUE, fontsize=15, weight="black", va="top", ha="right", linespacing=1.1)

    # the play
    box(ax, 0.05, 0.735, 0.90, 0.115, fc="#1f1416", ec=RED)
    ax.text(0.08, 0.818, "THE PLAY", color=RED, fontsize=14, weight="bold", va="center")
    ax.text(0.08, 0.770, f"UNDER {line:g}", color=TXT, fontsize=38, weight="black", va="center")
    ax.text(0.92, 0.805, f"Kalshi NO  {price}¢", color=TXT, fontsize=19, weight="bold", ha="right", va="center")
    ax.text(0.92, 0.765, f"Our sims: {p:.0%}  ·  edge +{100 * p - price - fee:.0f} pts", color=GREEN, fontsize=16,
            weight="bold", ha="right", va="center")

    # weather tiles
    tiles = [("RAIN", f"{wx['rain']:.0f}%", wx["rain"] >= 40),
             ("WIND", f"{wx['wind']:.0f} mph", wx["wind"] >= 10),
             ("TEMP", f"{wx['temp']:.0f}°" if wx.get("temp") is not None else "—", False),
             ("VEGAS TOTAL", f"{g['total']:g}", False)]
    for i, (k, v, hot) in enumerate(tiles):
        x = 0.05 + i * 0.2275
        box(ax, x, 0.615, 0.2125, 0.095)
        ax.text(x + 0.02, 0.69, k, color=DIM, fontsize=12, weight="bold", va="center")
        ax.text(x + 0.02, 0.645, v, color=BLUE if hot else TXT, fontsize=27, weight="black", va="center")

    # distribution of total points (smooth fit through the sims' mean and their under % at the pick line)
    mu = sim["fair_total"]
    sd = max(9.0, (line - mu) / z_of(p)) if p > 0.5 else 13.0
    a2 = fig.add_axes([0.08, 0.335, 0.84, 0.225], facecolor=BG)
    xs = [mu - 3.2 * sd + i * (6.4 * sd / 400) for i in range(401)]
    ys = [math.exp(-0.5 * ((x - mu) / sd) ** 2) for x in xs]
    a2.fill_between([x for x in xs if x <= line], [y for x, y in zip(xs, ys) if x <= line], color=GREEN, alpha=0.35, lw=0)
    a2.fill_between([x for x in xs if x >= line], [y for x, y in zip(xs, ys) if x >= line], color=RED, alpha=0.18, lw=0)
    a2.plot(xs, ys, color=TXT, lw=2)
    for v, c, ls in [(g["total"], GOLD, "--"), (line, GREEN, "-"), (mu, BLUE, ":")]:
        a2.axvline(v, color=c, lw=2.4, ls=ls)
    a2.set_xlim(max(0, mu - 3 * sd), mu + 3 * sd)
    for i, (c, lab) in enumerate([(BLUE, f"Model avg {mu:.1f}"), (GOLD, f"Vegas {g['total']:g}"), (GREEN, f"Our line {line:g}")]):
        x = 0.08 + i * 0.29
        ax.plot([x, x + 0.03], [0.585, 0.585], color=c, lw=4, transform=ax.transAxes)
        ax.text(x + 0.04, 0.585, lab, color=c, fontsize=14, weight="bold", va="center", transform=ax.transAxes)
    a2.set_yticks([]); a2.set_ylim(0, 1.05)
    a2.tick_params(colors=DIM, labelsize=12)
    for s in ("top", "right", "left"):
        a2.spines[s].set_visible(False)
    a2.spines["bottom"].set_color(LINE)
    a2.set_xlabel("Total points scored", color=DIM, fontsize=12)
    ax.text(0.05, 0.61 - 0.012, "", fontsize=1)
    ax.text(0.08, 0.268, f"Under {line:g} in {p:.0%} of 50,000 simulations  ·  "
            f"avg score {away} {sim['away_pts']:.1f}, {home} {sim['home_pts']:.1f}", color=TXT, fontsize=14, weight="bold")

    # why
    ax.text(0.05, 0.228, "WHY", color=RED, fontsize=14, weight="bold")
    why = [b for b in fx["why_lines"](wx, g)]
    for i, (big, small) in enumerate(why[:3]):
        y = 0.188 - i * 0.047
        ax.text(0.05, y, big, color=GREEN, fontsize=19, weight="black", va="center")
        ax.text(0.20, y, small, color=TXT, fontsize=14, va="center")
    footer(ax, "50,000 sims · Kalshi backtest 2025-26 · history 2009-25 · not financial advice")
    return fig


def why_lines(fx):
    def f(wx, g):
        out = []
        rain, wind = wx["rain"] >= 40, wx["wind"] >= 10
        cond = "rain_wind" if rain and wind else "rain" if rain else "wind"
        r = fx["roi"].get(cond)
        if r is not None:
            out.append((f"+{r:.0f}%", f"Kalshi ROI on this bet in {fx['cond_name'][cond]} games ({fx['roi_n'].get(cond, '?')} bets, 2025-26)"))
        if rain and fx.get("qb_yds") is not None:
            out.append((f"{fx['qb_yds']:+.0f}%", f"QB passing yards in rain vs normal  ·  pass TDs {fx['qb_td']:+.0f}%"))
        if fx.get("under_pct"):
            k = cond if cond in fx["under_pct"] else ("rain" if rain else "wind")
            nm = {"rain_wind": "rain + wind", "rain": "rain", "wind": "10-14 mph wind"}[k]
            out.append((f"{fx['under_pct'][k]:.0f}%", f"of {nm} games went under the closing total since {fx['since']} "
                                                       f"(avg {fx['under_pts'].get(k, 0):.1f} pts under)"))
        return out
    return f


def hbar(fig, rect, rows, title, fmt="{:+.0f}%", note=None, xmax=None):
    a = fig.add_axes(rect, facecolor=BG)
    labs = [r[0] for r in rows][::-1]; vals = [r[1] for r in rows][::-1]; ns = [r[2] if len(r) > 2 else None for r in rows][::-1]
    cols = [GREEN if v > 0 else RED for v in vals]
    a.barh(range(len(vals)), vals, color=cols, height=0.62)
    m = xmax or max(abs(v) for v in vals) * 1.35
    a.set_xlim(min(0, min(vals) - m * 0.45), max(0, max(vals)) + m * 0.35)
    for i, (v, n) in enumerate(zip(vals, ns)):
        t = fmt.format(v) + (f"   n={n}" if n else "")
        a.text(v + (m * 0.02 if v >= 0 else -m * 0.02), i, t, color=TXT, fontsize=14, weight="bold", va="center",
               ha="left" if v >= 0 else "right")
    a.set_yticks(range(len(labs))); a.set_yticklabels(labs, color=TXT, fontsize=14)
    a.set_xticks([]); a.axvline(0, color=LINE, lw=1.2)
    for sp in a.spines.values():
        sp.set_visible(False)
    a.tick_params(length=0)
    fig.text(0.05, rect[1] + rect[3] + 0.018, title, color=TXT, fontsize=18, weight="black")
    if note:
        fig.text(0.05, rect[1] - 0.022, note, color=DIM, fontsize=12, va="top")
    return a


def edges_card(A):
    fig, ax = canvas(16)
    ax.text(0.05, 0.965, "WEATHER", color=TXT, fontsize=46, weight="black", va="top")
    ax.text(0.40, 0.965, "EDGES", color=RED, fontsize=46, weight="black", va="top")
    ax.text(0.05, 0.917, A.get("subtitle", "Backtested on real Kalshi prices · forecasts only (no hindsight weather)"),
            color=DIM, fontsize=14, va="top")
    ax.plot([0.05, 0.95], [0.895, 0.895], color=RED, lw=2)
    hbar(fig, [0.30, 0.68, 0.62, 0.17], A["bars_cond"], "Game total UNDERS on Kalshi · ROI by weather",
         note=A.get("note_cond"))
    hbar(fig, [0.30, 0.43, 0.62, 0.17], A["bars_lead"], "When you buy matters · ROI by days before kickoff",
         note=A.get("note_lead"))
    hbar(fig, [0.30, 0.13, 0.62, 0.22], A["bars_pos"], "What rain does to players · vs their normal", note=A.get("note_pos"))
    footer(ax, A.get("footer", "Oxtail Lab · Kalshi 2025-26 · NFL games since 2016"))
    return fig


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    P = load(ROOT / "docs" / "data" / "props_lab.json", {})
    W = (load(ROOT / "data" / "wx_now.json", {}) or {}).get("games", {})
    A = load(ROOT / "research" / "charts" / "facts.json", {})
    fx = {"roi": A.get("roi", {}),
          "roi_n": A.get("roi_n", {}),
          "cond_name": A.get("cond_name", {"rain_wind": "rain", "rain": "rain", "wind": "windy (10+ mph)"}),
          "under_pts": A.get("under_pts", {}),
          "qb_yds": A.get("qb_yds"), "qb_td": A.get("qb_td"),
          "under_pct": A.get("under_pct"), "since": A.get("since", 2009)}
    fx["why_lines"] = why_lines(fx)
    buys = [b for b in (P.get("kalshi", {}).get("buys") or []) if b.get("angle")]
    made = []
    for g in P.get("games", []):
        key = f"{g['away']}@{g['home']}"
        picks = [b for b in buys if b.get("home") == g["home"] and b.get("away") == g["away"]]
        if not picks or g.get("started"):
            continue
        pick = max(picks, key=lambda b: b.get("ev") or 0)
        w = W.get(key) or {}
        wx = {"rain": w.get("rain") if w.get("rain") is not None else (g.get("weather") or {}).get("rain", 0),
              "wind": w.get("wind") if w.get("wind") is not None else (g.get("weather") or {}).get("wind", 0),
              "temp": (g.get("weather") or {}).get("temp")}
        fig = game_card(g, pick, wx, fx)
        fn = OUT / f"game_{g['away']}_{g['home']}.png"
        fig.savefig(fn, facecolor=BG); plt.close(fig); made.append(fn)
    if A.get("bars_cond"):
        fig = edges_card(A); fn = OUT / "weather_edges.png"; fig.savefig(fn, facecolor=BG); plt.close(fig); made.append(fn)
    print("\n".join(str(m) for m in made))




# ---------------- by-conditions heatmaps ----------------
GROUPS = [("indoor", "INDOOR"), ("outdoor_normal", "OUTDOOR NORMAL"), ("rain", "RAIN"), ("wind15", "WIND 15+ MPH")]


def heat(pct, small):
    """cell color from % vs own mark"""
    if pct is None:
        return PANEL
    t = max(-1.0, min(1.0, pct / 30.0))
    base = (0x16, 0x1b, 0x22)
    tgt = (0x23, 0x86, 0x36) if t > 0 else (0xb6, 0x2a, 0x2a)
    k = abs(t) * (0.45 if small else 1.0)
    c = tuple(int(b + (g - b) * k) for b, g in zip(base, tgt))
    return "#%02x%02x%02x" % c


def cond_table(D, kind, top=24):
    qb = kind == "qb"
    rows = D["rows"][:top]
    mets = [("fp_db", "FP/DB", "{:.2f}"), ("ypa", "YPA", "{:.1f}")] if qb else \
           [("car_pg", "CAR/G", "{:.1f}"), ("ypc", "YPC", "{:.1f}"), ("ppr_per_touch", "PTS/TCH", "{:.2f}")]
    n_key = "n_db" if qb else "n_touches"
    H = 3.9 + 0.43 * (len(rows) + 1)
    fig, ax = canvas(H)
    ax.set_ylim(0, H); ax.set_xlim(0, 10.8)
    T = lambda x, y, s, **k: ax.text(x, y, s, transform=ax.transData, **k)
    T(0.5, H - 0.45, "QB PLAY BY" if qb else "RB PLAY BY", color=TXT, fontsize=40, weight="black", va="top")
    T(4.55 if qb else 4.5, H - 0.45, "CONDITIONS", color=RED, fontsize=40, weight="black", va="top")
    sub = ("Fantasy pts per dropback & yards per attempt" if qb else "Carries per game, yards per carry & PPR pts per touch") + \
          f"  ·  color = vs his own mark  ·  2024-26 seasons"
    T(0.5, H - 1.25, sub, color=DIM, fontsize=12, va="top")
    ax.plot([0.5, 10.3], [H - 1.6, H - 1.6], color=RED, lw=2)
    x0, gw = 3.3, 1.75
    cw = gw / len(mets)
    yh = H - 2.05
    for gi, (g, lab) in enumerate(GROUPS):
        gx = x0 + gi * gw
        T(gx + gw / 2, yh, lab, color=BLUE if g in ("rain", "wind15") else TXT, fontsize=11.5, weight="black", ha="center")
        for mi, (_, ml, _) in enumerate(mets):
            T(gx + (mi + 0.5) * cw, yh - 0.32, ml, color=DIM, fontsize=9.5, weight="bold", ha="center")
    T(0.5, yh - 0.32, "PLAYER", color=DIM, fontsize=9.5, weight="bold")
    allrows = [dict(D["league_avg"], **{"_name": "LEAGUE AVERAGE", "_lg": True})] + rows
    for ri, r in enumerate(allrows):
        y = yh - 0.75 - ri * 0.43
        lg = r.get("_lg")
        name = r.get("_name") or f"{r.get('qb') or r.get('rb')}"
        T(0.5, y, ("" if lg else f"{ri:>2}  ") + name, color=RED if lg else TXT, fontsize=12, weight="black" if lg else "bold", va="center")
        if not lg:
            T(3.15, y, r.get("team", ""), color=DIM, fontsize=10, ha="right", va="center")
        for gi, (g, _) in enumerate(GROUPS):
            c = r.get(g) or {}
            small = c.get("small_sample", False) or not c
            for mi, (mk, _, f) in enumerate(mets):
                x = x0 + gi * gw + mi * cw
                v = c.get(mk)
                pct = (c.get("vs_own_pct") or {}).get(mk)
                ax.add_patch(FancyBboxPatch((x + 0.03, y - 0.18), cw - 0.06, 0.36, boxstyle="round,pad=0,rounding_size=0.04",
                                            fc=heat(pct, small), ec=LINE if small else "none", lw=0.8, ls="--" if small else "-"))
                if v is None or not c.get(n_key):
                    T(x + cw / 2, y, "—", color=DIM, fontsize=10, ha="center", va="center"); continue
                T(x + cw / 2, y + 0.04, f.format(v), color=TXT if not small else DIM, fontsize=11, weight="black", ha="center", va="center")
                if pct is not None and mi == 0:
                    T(x + cw / 2, y - 0.12, f"{'▲' if pct >= 0 else '▼'}{abs(pct):.0f}% · {c.get(n_key)}", color=DIM, fontsize=6.5,
                      ha="center", va="center")
                elif pct is not None:
                    T(x + cw / 2, y - 0.12, f"{'▲' if pct >= 0 else '▼'}{abs(pct):.0f}%", color=DIM, fontsize=6.5, ha="center", va="center")
        if lg:
            ax.plot([0.5, 10.3], [y - 0.24, y - 0.24], color=LINE, lw=1)
    lab = "dropbacks" if qb else "touches"
    T(0.5, 0.8, f"▲▼ vs that player's own 2024-26 average · small number = {lab} · dashed = under 40 {lab} (small sample)  ·  "
                 "rain/wind from nflverse game data", color=DIM, fontsize=9.5)
    ax.plot([0.5, 10.3], [0.5, 0.5], color=LINE, lw=1)
    T(0.5, 0.25, "OXTAIL LAB", color=RED, fontsize=13, weight="black", va="center")
    lg = D["league_avg"]["rain"]["vs_own_pct"]
    k = "fp_db" if qb else "ypc"
    T(10.3, 0.25, f"League in rain: {'FP/DB' if qb else 'YPC'} {lg[k]:+.0f}% vs normal", color=TXT, fontsize=11, weight="bold",
      ha="right", va="center")
    return fig


MAIN = {"QB": ("passing_yards", "pass yds"), "RB": ("rushing_yards", "rush yds"), "WR": ("receiving_yards", "rec yds"),
        "TE": ("receiving_yards", "rec yds")}


def players_card(P, top=14):
    rows = []
    for x in P["players"]:
        if not x.get("n_bad") or x["n_bad"] < 4 or x["game"].endswith("DEN"):
            continue
        k, lab = MAIN[x["pos"]]
        ch = (x.get("change_pct") or {}).get(k)
        if ch is None or (x["normal"].get(k) or 0) < 10:
            continue
        rows.append((x, k, lab, ch))
    rows.sort(key=lambda r: r[3])
    pick = rows[:top - 4] + rows[-4:] if len(rows) > top else rows
    H = 4.2 + 0.62 * len(pick)
    fig, ax = canvas(H)
    ax.set_ylim(0, H); ax.set_xlim(0, 10.8)
    T = lambda x, y, s_, **k: ax.text(x, y, s_, transform=ax.transData, **k)
    T(0.5, H - 0.45, "RAIN GAME", color=TXT, fontsize=40, weight="black", va="top")
    T(4.95, H - 0.45, "PLAYERS", color=RED, fontsize=40, weight="black", va="top")
    T(0.5, H - 1.25, "Week 13 players in rain/wind games · their career bad-weather games vs normal games (4+ bad games only)",
      color=DIM, fontsize=12, va="top")
    ax.plot([0.5, 10.3], [H - 1.6, H - 1.6], color=RED, lw=2)
    yh = H - 2.0
    for x_, t, ha in [(0.5, "PLAYER", "left"), (4.3, "BAD GAMES", "center"), (5.4, "NORMAL → BAD", "center"),
                      (8.6, "CHANGE", "center")]:
        T(x_, yh, t, color=DIM, fontsize=10.5, weight="bold", ha=ha)
    for i, (x, k, lab, ch) in enumerate(pick):
        y = yh - 0.6 - i * 0.62
        if i == len(pick) - 4 and len(rows) > top:
            ax.plot([0.5, 10.3], [y + 0.31, y + 0.31], color=LINE, lw=1, ls="--")
        T(0.5, y + 0.08, x["name"], color=TXT, fontsize=14, weight="black", va="center")
        T(0.5, y - 0.2, f"{x['pos']} · {x['team']} vs {x['opp']}", color=DIM, fontsize=10, va="center")
        T(4.3, y, str(x["n_bad"]), color=TXT, fontsize=14, weight="bold", ha="center", va="center")
        T(5.4, y, f"{x['normal'][k]:.0f} → {x['bad'][k]:.0f} {lab}", color=TXT, fontsize=13, ha="center", va="center")
        w = max(-1, min(1, ch / 70)) * 1.1
        c = GREEN if ch > 0 else RED
        ax.add_patch(FancyBboxPatch((8.6 + min(0, w), y - 0.14), abs(w), 0.28, boxstyle="round,pad=0,rounding_size=0.05", fc=c, ec="none"))
        ax.plot([8.6, 8.6], [y - 0.24, y + 0.24], color=LINE, lw=1)
        T(8.6 + w + (0.08 if ch > 0 else -0.08), y, f"{ch:+.0f}%", color=c, fontsize=13, weight="black",
          ha="left" if ch > 0 else "right", va="center")
    lp = P.get("league_pos_change_pct") or {}
    T(0.5, 0.85, "Raw averages, not adjusted for opponent or role. Bad weather = outdoor rain or 15+ mph wind, 2016-26 (nflverse).",
      color=DIM, fontsize=9.5)
    ax.plot([0.5, 10.3], [0.55, 0.55], color=LINE, lw=1)
    T(0.5, 0.28, "OXTAIL LAB", color=RED, fontsize=13, weight="black", va="center")
    T(10.3, 0.28, "League in bad weather: QB pass yds -9% · WR rec yds -11%", color=TXT, fontsize=11, weight="bold", ha="right", va="center")
    return fig


def tables():
    out = []
    for kind in ("qb", "rb"):
        D = load(ROOT / "research" / "charts" / f"{kind}_conditions.json")
        if not D:
            continue
        fig = cond_table(D, kind, 24 if kind == "qb" else 24)
        fn = OUT / f"{kind}_by_conditions.png"; fig.savefig(fn, facecolor=BG); plt.close(fig); out.append(fn)
    P = load(ROOT / "research" / "charts" / "player_wx.json")
    if P:
        fig = players_card(P); fn = OUT / "rain_game_players.png"; fig.savefig(fn, facecolor=BG); plt.close(fig); out.append(fn)
    return out


if __name__ == "__main__":
    main()
    print("\n".join(str(x) for x in tables()))
