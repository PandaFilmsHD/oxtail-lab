"""Week 13 2026 application of the NEW-PROMISING total-ladder shift (rain+wind forecasts -> also the at-total rung).
Prices from data/kalshi.json (snapshot), fair win rates = blend of 2009-25 measured history and 2025-26 forecast market test.
python -I week13.py -> week13.csv"""
import json, math, csv, pathlib
ROOT = pathlib.Path("/home/claude/oxtail-lab"); HERE = ROOT / "research/wx_score"
K = json.load(open(ROOT / "data/kalshi.json"))["games"]
def fee(c):
    n = max(1, round(25 / c)); return math.ceil(7 * n * c * (1 - c) - 1e-9) / 100 / n
# fair P(under) by rung, rain+wind forecast (pp>=60 & wind>=10): history 61.5/68.8/77.1, market 56-67/67/72-83 -> shaded for forecast misses
FAIR_RW = {-3: 0.56, 0: 0.64, 3: 0.73}
FAIR_R = {0: 0.58, 3: 0.69}          # rain without wind (CLE): weaker in the market test
G = {"CHI": ("JAX@CHI", FAIR_RW), "TEN": ("WAS@TEN", FAIR_RW), "PIT": ("HOU@PIT SNF", FAIR_RW), "CLE": ("CIN@CLE", FAIR_R)}
rows = []
for h, (name, fair) in G.items():
    tot = [r for r in K[h]["total"] if r["bid"] and r["ask"] and r["ask"] - r["bid"] <= 0.08]
    line = min(tot, key=lambda r: abs((r["bid"] + r["ask"]) / 2 - 0.5))["strike"]
    for k, p in fair.items():
        r = min(tot, key=lambda r: abs(r["strike"] - (line + k)))
        c = round(1 - r["bid"], 2); f = fee(c)
        maxc = math.floor(100 * (p / 1.05 - fee(p / 1.05))) / 100     # >= ~5% EV after fee
        rows.append({"game": name, "kalshi_line": line, "rung": k, "market": f"KXNFLTOTAL over {r['strike']}", "side": "NO (under)", "strike": r["strike"],
                     "price_now": c, "fair": p, "ev_now%": round(100 * (p / (c + f) - 1), 1), "max_price": maxc, "ticker": r.get("ticker")})
w = csv.DictWriter(open(HERE / "week13.csv", "w", newline=""), fieldnames=list(rows[0])); w.writeheader(); w.writerows(rows)
for r in rows: print(r)
