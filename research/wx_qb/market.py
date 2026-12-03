"""Kalshi 2025-26 market test for QB weather ideas, on research/rain_props/bets.csv.gz (real two-sided quotes, taker fee, one bet per
player x market x game x timing x rung). Forecast-only conditions (day-1 forecast for kick/h3_24, day-2 for d1_2):
  f_wind10   : forecast wind 10-15 mph, no rain flag (pp<40, precip<1), no snow/cold<=33
  f_wind15   : wind >=15, dry     f_windy: wind >=10 dry     f_snow: snow>0.3cm or temp<=33 with pp>=40     f_cold: temp<32 dry
  f_rain60   : pp>=60 or precip>=2 (no snow)     f_normal: pp<30, wind<10, temp>=40
  python -I research/wx_qb/market.py  -> market.json
"""
import json, pathlib
import numpy as np, pandas as pd
HERE = pathlib.Path(__file__).parent; ROOT = HERE.parents[1]
rng = np.random.default_rng(3)


def summ(z):
    if len(z) == 0:
        return None
    g = z.groupby("gid")[["pnl", "stake"]].sum()
    bs = [g.pnl.values[i].sum() / g.stake.values[i].sum() for i in (rng.integers(0, len(g), len(g)) for _ in range(500))] if len(g) > 2 else [0]
    return {"n": len(z), "games": z.gid.nunique(), "win": round(100 * (z.pay > 0.5).mean(), 1), "px": round(z.c.mean(), 3),
            "roi": round(100 * z.pnl.sum() / z.stake.sum(), 1), "ci": [round(100 * np.percentile(bs, 2.5), 1), round(100 * np.percentile(bs, 97.5), 1)],
            "halves": {h: [round(100 * zz.pnl.sum() / zz.stake.sum(), 1), len(zz)] for h, zz in z.groupby("half")}}


def main():
    B = pd.read_csv(ROOT / "research/rain_props/bets.csv.gz")
    B = B[(B.pos == "QB") & B.st.isin(["pass_yds", "pass_tds", "rush_yds", "td"])].copy()
    B["pnl"] = B.pay - B.c - B.fee; B["stake"] = B.c + B.fee
    # player team -> home/away, spread
    S = pd.concat([pd.read_csv(f"/home/claude/rpdata/sp/w_{y}.csv", usecols=["player_display_name", "team", "season", "week"], low_memory=False) for y in (2025, 2026)])
    S = S.drop_duplicates(["player_display_name", "season", "week"])
    B = B.merge(S.rename(columns={"player_display_name": "player"}), on=["player", "season", "week"], how="left")
    G = pd.read_csv("/home/claude/rpdata/games.csv")[["game_id", "home_team", "away_team", "spread_line", "total_line"]].rename(columns={"game_id": "gid"})
    B = B.merge(G, on="gid", how="left")
    B["home"] = B.team == B.home_team
    B["spr"] = np.where(B.home, B.spread_line, -B.spread_line)     # + = this QB's team favored
    pp, pr, w, t, sn = B.f_pp.fillna(0), B.f_pr.fillna(0), B.f_w.fillna(0), B.f_t.fillna(60), B.f_sn.fillna(0)
    snow = (sn > 0.3) | ((t <= 33) & (pp >= 40))
    wet = (pp >= 40) | (pr >= 1)
    C = {"all": pd.Series(True, index=B.index),
         "f_normal": (pp < 30) & (w < 10) & (t >= 40),
         "f_wind10": (w >= 10) & (w < 15) & ~wet & ~snow, "f_wind15": (w >= 15) & ~wet & ~snow, "f_windy": (w >= 10) & ~wet & ~snow,
         "f_wind12": (w >= 12) & ~wet & ~snow,
         "f_snow": snow, "f_cold": (t < 32) & ~wet & ~snow, "f_cold40": (t < 40) & ~wet & ~snow,
         "f_rain60": ((pp >= 60) | (pr >= 2)) & ~snow, "f_rain40": ((pp >= 40) | (pr >= 1)) & ~snow,
         "f_rainwind": ((pp >= 60) | (pr >= 2)) & ~snow & (w >= 10),
         "f_bad_any": (((pp >= 60) | (pr >= 2)) | (w >= 10)) & ~snow}
    C["f_windy_away"] = C["f_windy"] & ~B.home; C["f_windy_home"] = C["f_windy"] & B.home
    C["f_rain60_dog"] = C["f_rain60"] & (B.spr <= -3); C["f_rain60_fav"] = C["f_rain60"] & (B.spr >= 3)
    C["f_wind_or_rain_away"] = (C["f_windy"] | C["f_rain60"]) & ~B.home
    for k, v in C.items():
        B[k] = v.values
    out = {}
    for st in ["pass_yds", "pass_tds", "rush_yds", "td"]:
        for when in ["h3_24", "d1_2", "kick"]:
            for tgt in [0.5, 0.6]:
                for side in ["under", "over"]:
                    z0 = B[(B.st == st) & (B.when == when) & (B.tgt == tgt) & (B.side == side)]
                    for c in C:
                        r = summ(z0[z0[c]])
                        if r:
                            out[f"{st}|{when}|{tgt}|{side}|{c}"] = r
    (HERE / "market.json").write_text(json.dumps(out, indent=0))
    B.to_csv(HERE / "market_bets.csv.gz", index=False)
    for st in ["pass_yds", "pass_tds", "rush_yds", "td"]:
        for side in ["under", "over"]:
            for when in ["h3_24", "d1_2"]:
                print(f"\n== {st} {side} {when}  (rung 50c | 60c): ROI% [CI] n")
                for c in C:
                    s = ""
                    for tgt in [0.5, 0.6]:
                        r = out.get(f"{st}|{when}|{tgt}|{side}|{c}")
                        s += (f"{r['roi']:+6.1f} [{r['ci'][0]:+.0f},{r['ci'][1]:+.0f}] n={r['n']:3d} win={r['win']:.0f}  " if r else "-  ").ljust(44)
                    print(f"  {c:20s} {s}")


if __name__ == "__main__":
    main()
