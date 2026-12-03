"""Apply wx_qb rules to the current slate (data/kalshi.json quotes, data/wx_now.json forecasts) -> w13_bets.csv
 W15 (VALID-small-n): forecast wind >=15 mph (dry or wet, not snow) -> QB Pass yds UNDER on rung whose NO price is nearest 50c. Max 0.56.
 SNOW-RUSH (PROMISING): snow forecast -> QB Rush yds OVER on rung whose YES ask is nearest 50c. Max 0.52, half stake.
 Rain-only games are covered by research/rain_props (rules A/B); W15 bets in rain games are the SAME bet as rule B (do not double)."""
import csv, json, pathlib
ROOT = pathlib.Path(__file__).parents[2]
K = json.loads((ROOT / "data/kalshi.json").read_text()); W = json.loads((ROOT / "data/wx_now.json").read_text())["games"]
rows = []
for key, g in W.items():
    if not g.get("outdoor"):
        continue
    ev = g["away"] + g["home"]
    evs = {ev, ev.replace("JAX", "JAC"), ev.replace("WAS", "WSH")}
    players = [p for p in K["props"].values() if p.get("ev", "")[7:] in evs]
    wind, snow = g.get("wind") or 0, g.get("snow")
    for p in players:
        if wind >= 15 and not snow and "Pass yds" in p:
            q = [r for r in p["Pass yds"] if r.get("no_ask")]
            r = min(q, key=lambda r: abs(r["no_ask"] - 0.5))
            rows.append([key, "W15", p["name"], "Pass yds", "UNDER", r["strike"], r["no_ask"], 0.56, "same bet as rain rule B" if (g.get("rain") or 0) >= 70 else "new"])
        if snow and "Rush yds" in p and "Pass yds" in p:
            q = [r for r in p["Rush yds"] if r.get("ask")]
            r = min(q, key=lambda r: abs(r["ask"] - 0.5))
            rows.append([key, "SNOW-RUSH", p["name"], "Rush yds", "OVER", r["strike"], r["ask"], 0.52, "promising, half stake"])
with open(pathlib.Path(__file__).parent / "w13_bets.csv", "w", newline="") as f:
    w = csv.writer(f); w.writerow(["game", "rule", "player", "market", "side", "strike", "price_now", "max_price", "note"]); w.writerows(rows)
for r in rows:
    print(r)
