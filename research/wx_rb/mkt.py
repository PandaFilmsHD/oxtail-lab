"""Kalshi 2025-26 market test for the RB / run-game survivors from hist.py.
Reuses research/rain_props/bets.csv.gz (real two-sided quotes bid>0 & spread<=8c, one bet per player x market x game x timing x side x rung,
taker fee, DNP settles at settlement value). Weather = PRE-GAME FORECAST only (day-1 forecast for h3_24, day-2 for d1_2).
Adds per-bet context known before kickoff: RB role (season-to-date carries/game and share of team RB carries, from prior weeks only),
weight (power >=225 lb), team spread, surface (grass vs turf).
  python -I research/wx_rb/mkt.py   -> mkt.json
"""
import json, pathlib, sys
import numpy as np, pandas as pd
HERE = pathlib.Path(__file__).parent; ROOT = HERE.parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import kalshi_backtest as kb
RP = pathlib.Path("/home/claude/rpdata")
rng = np.random.default_rng(3)


def roles():
    S = pd.concat([pd.read_csv(RP / "sp" / f"w_{y}.csv", usecols=["player_id", "player_display_name", "position", "team", "season", "week", "season_type", "carries", "targets"], low_memory=False)
                   for y in (2025, 2026)])
    S = S[(S.position == "RB")].copy()
    S["k"] = S.player_display_name.astype(str).map(kb.key)
    S = S.sort_values(["k", "season", "week"])
    tc = S.groupby(["team", "season", "week"]).carries.transform("sum")
    S["share"] = S.carries / tc.replace(0, np.nan)
    g = S.groupby(["k", "season"])
    S["e_car"] = g.carries.transform(lambda s: s.shift().expanding().mean())
    S["e_share"] = g.share.transform(lambda s: s.shift().expanding().mean())
    S["e_tgt"] = g.targets.transform(lambda s: s.shift().expanding().mean())
    S["nprior"] = g.cumcount()
    return S


def summ(z):
    if len(z) == 0:
        return None
    g = z.groupby("gid")[["pnl", "stake"]].sum()
    bs = [g.pnl.values[i].sum() / g.stake.values[i].sum() for i in (rng.integers(0, len(g), len(g)) for _ in range(500))] if len(g) > 2 else [0]
    h = {k: [round(100 * v.pnl.sum() / v.stake.sum(), 1), len(v)] for k, v in z.groupby("yr")}
    return {"n": len(z), "games": int(z.gid.nunique()), "win": round(100 * (z.pay > 0.5).mean(), 1), "px": round(z.c.mean(), 3),
            "roi": round(100 * z.pnl.sum() / z.stake.sum(), 1), "ci": [round(100 * np.percentile(bs, 2.5), 1), round(100 * np.percentile(bs, 97.5), 1)], "by_season": h}


def main():
    B = pd.read_csv(ROOT / "research/rain_props/bets.csv.gz")
    B = B[B.pos == "RB"].copy()
    B["pnl"] = B.pay - B.c - B.fee; B["stake"] = B.c + B.fee; B["yr"] = B.season.astype(str)
    B["k"] = B.player.astype(str).map(kb.key)
    S = roles()
    # pre-game role: the row for this game week holds expanding means of PRIOR weeks only (shifted); if the player has no row this week
    # (DNP), fall back to his latest earlier row's expectation
    S2 = S[["k", "season", "week", "team", "e_car", "e_share", "e_tgt", "nprior"]]
    B = B.sort_values("week"); S2 = S2.sort_values("week")
    B = pd.merge_asof(B, S2, on="week", by=["k", "season"], direction="backward")
    P = pd.read_parquet("/home/claude/sa_raw/players.parquet", columns=["display_name", "weight", "position"])
    P = P[P.position == "RB"].assign(k=lambda d: d.display_name.map(kb.key)).drop_duplicates("k").set_index("k")
    B["weight"] = B.k.map(P.weight)
    G = pd.read_csv(RP / "games.csv").set_index("game_id")
    home = B.gid.map(G.home_team)
    B["spread"] = np.where(B.team == home, B.gid.map(G.spread_line), -B.gid.map(G.spread_line))
    B["grass"] = B.gid.map(G.surface).fillna("").str.strip().isin(["grass", "dessograss"])
    fsnow = (B.f_sn.fillna(0) > 0.3) | (B.f_t.fillna(60) <= 33)
    B["f_rain"] = ((B.f_pp.fillna(0) >= 60) | (B.f_pr.fillna(0) >= 2)) & ~fsnow
    B["f_wet"] = ((B.f_pp.fillna(0) >= 40) | (B.f_pr.fillna(0) >= 1)) & ~fsnow
    B["f_snow"] = fsnow & ((B.f_pp.fillna(0) >= 40) | (B.f_sn.fillna(0) > 0.3))
    B["f_cold"] = (B.f_t.fillna(60) <= 32) & (B.f_pp.fillna(0) < 30)
    B["f_normal"] = (B.f_pp.fillna(100) < 30) & (B.f_w.fillna(99) < 10) & ~fsnow
    B["bellcow"] = (B.e_share >= 0.6) | (B.e_car >= 15)
    B["power"] = B.weight >= 225
    B["fav3"] = B.spread >= 3
    B["dog3"] = B.spread <= -3
    B.to_csv(HERE / "rb_bets.csv.gz", index=False)
    out = {}
    SUBS = {"all": lambda d: d.st.notna(), "bellcow": lambda d: d.bellcow, "nonbell": lambda d: ~d.bellcow, "power": lambda d: d.power, "notpower": lambda d: ~d.power,
            "fav3": lambda d: d.fav3, "dog3": lambda d: d.dog3, "grass": lambda d: d.grass, "turf": lambda d: ~d.grass,
            "bell_fav3": lambda d: d.bellcow & d.fav3, "power_or_bell": lambda d: d.power | d.bellcow, "hi_tgt": lambda d: d.e_tgt >= 3.5}
    for when in ["h3_24", "d1_2", "kick"]:
        for tgt in [0.5, 0.6]:
            for st in ["rush_yds", "rec_yds", "rec", "td", "recall"]:
                if st == "td" and tgt != 0.5:
                    continue
                for side in ["under", "over"]:
                    z0 = B[(B.when == when) & (B.tgt == tgt) & (B.side == side) & ((B.st == st) if st != "recall" else B.st.isin(["rec_yds", "rec"]))]
                    for wx in ["f_normal", "f_rain", "f_wet", "f_snow", "f_cold", "rain"]:
                        for sn, sf in SUBS.items():
                            r = summ(z0[z0[wx].astype(bool) & sf(z0).fillna(False).astype(bool)])
                            if r and r["n"] >= 5:
                                out[f"{when}|{tgt}|{st}|{side}|{wx}|{sn}"] = r
    json.dump(out, open(HERE / "mkt.json", "w"), indent=0)
    for k, v in out.items():
        if "|f_normal|" in k and not k.endswith("|all"):
            continue
        if k.startswith("kick"):
            continue
        print(k.ljust(48), f"n={v['n']:4d} g={v['games']:3d} win={v['win']:5.1f} px={v['px']:.2f} ROI={v['roi']:+6.1f} ci={v['ci']} {v['by_season']}")


if __name__ == "__main__":
    main()
