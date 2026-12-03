"""Apply the weather prop rules to the current Kalshi board (data/kalshi.json) for chosen games.
Rules (bet 3-24h before kickoff, only if the day-1 forecast for the 4-hour game window still shows rain prob >= 70% (>=60% = weaker tier), not snow):
  A  QB pass TDs UNDER, rung whose NO price is nearest 60c (must be 50-70c)
  B  QB pass yds UNDER, rung whose NO price is nearest 50c (40-60c)
  C  RB rec yds / catches UNDER, rung nearest 50c (40-60c)
  D  TE rec yds / catches UNDER, rung nearest 60c (50-70c)   [weaker]
'fair' = Kalshi's own mid curve shifted by the history effect (line-adjusted, rain+wind10 if forecast wind>=10) -> P(under);
'pay up to' = min(band ceiling, fair_half - fee - 0.02) where fair_half uses HALF the history effect (assume the market priced in half).
  python research/rain_props/apply_week.py JACCHI CINCLE WASTEN HOUPIT
"""
import json, math, sys, pathlib
import numpy as np, pandas as pd
HERE = pathlib.Path(__file__).parent; ROOT = HERE.parents[1]
sys.path.insert(0, str(ROOT / "scripts")); import kalshi_backtest as kb
K = json.load(open(ROOT / "data/kalshi.json"))
S = pd.read_csv("/home/claude/rpdata/sp/w_2026.csv", usecols=["player_display_name", "position", "team", "week"], low_memory=False).dropna()
S = S.sort_values("week"); POS = {kb.key(n): p for n, p in zip(S.player_display_name, S.position)}; TEAM = {kb.key(n): t for n, t in zip(S.player_display_name, S.team)}
# line-adjusted history effects (hist_effects.json): rain / rain_wind10
H = json.load(open(HERE / "hist_effects.json"))
EFF = {("Pass yds", "QB"): "QB|passing_yards", ("Pass TDs", "QB"): "QB|passing_tds", ("Rec yds", "RB"): "RB|receiving_yards", ("Rec yds", "TE"): "TE|receiving_yards",
       ("Catches", "RB"): "RB|receptions", ("Catches", "TE"): "TE|receptions", ("Rec yds", "WR"): "WR|receiving_yards", ("Rush yds", "RB"): "RB|rushing_yards"}
RULE = {("Pass TDs", "QB"): ("A", 0.6), ("Pass yds", "QB"): ("B", 0.5), ("Rec yds", "RB"): ("C", 0.5), ("Catches", "RB"): ("C", 0.5),
        ("Rec yds", "TE"): ("D", 0.6), ("Catches", "TE"): ("D", 0.6)}
WINDY = {"JACCHI": True, "CINCLE": False, "WASTEN": True, "HOUPIT": True}


def fee(c):
    n = max(1, round(25 / c)); return math.ceil(7 * n * c * (1 - c) - 1e-9) / 100 / n


def p_over(L, k):
    """market P(stat > k) by interpolating yes-mids over strikes (log-linear in strike)"""
    pts = sorted((x["strike"], ((x["bid"] or 0) + x["ask"]) / 2) for x in L if x.get("ask"))
    ks, ps = [p[0] for p in pts], [p[1] for p in pts]
    if k <= ks[0]: return ps[0]
    if k >= ks[-1]: return ps[-1]
    return float(np.interp(k, ks, ps))


def fair_under(L, k, eff, count):
    if count:   # Poisson on pass TDs: solve lambda from market P(>=k+0.5) then scale
        p = p_over(L, k); lo, hi = 0.01, 8
        for _ in range(60):
            lam = (lo + hi) / 2; q = 1 - sum(math.exp(-lam) * lam ** i / math.factorial(i) for i in range(int(k) + 1))
            lo, hi = (lam, hi) if q < p else (lo, lam)
        lam *= (1 + eff); return sum(math.exp(-lam) * lam ** i / math.factorial(i) for i in range(int(k) + 1))
    return 1 - p_over(L, k / (1 + eff))


rows = []
for pk, v in K["props"].items():
    ev = v["ev"][7:]
    if ev not in sys.argv[1:]:
        continue
    pos = POS.get(kb.key(v["name"]), "?")
    for mk, L in v.items():
        if not isinstance(L, list) or (mk, pos) not in RULE:
            continue
        rule, tgt = RULE[(mk, pos)]
        q = [x for x in L if x.get("bid")]
        if not q:
            continue
        x = min(q, key=lambda x: abs((1 - x["bid"]) - tgt)); c = round(1 - x["bid"], 2)
        e = H[f"{EFF[(mk, pos)]}|{'rain_wind10' if WINDY.get(ev) else 'rain'}"]["eff_lineadj"] / 100
        fu = fair_under(L, x["strike"], e, mk == "Pass TDs"); fh = fair_under(L, x["strike"], e / 2, mk == "Pass TDs")
        cap = min(tgt + 0.10, round(fh - fee(fh) - 0.02, 2))
        rows.append({"game": ev, "rule": rule, "player": v["name"], "team": TEAM.get(kb.key(v["name"])), "pos": pos, "market": mk, "side": "UNDER", "strike": x["strike"],
                     "no_price_now": c, "in_band": abs(c - tgt) <= 0.10, "fair_full": round(fu, 2), "fair_half": round(fh, 2), "pay_up_to": cap,
                     "bet_now": abs(c - tgt) <= 0.10 and c <= cap})
R = pd.DataFrame(rows).sort_values(["game", "rule", "player"])
pd.set_option("display.width", 250); print(R.to_string(index=False))
R.to_csv(HERE / "week13_bets.csv", index=False)
