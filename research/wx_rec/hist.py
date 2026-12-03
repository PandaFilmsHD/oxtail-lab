"""History 2009-2025: receiver / TE / RB-receiving effects of bad weather vs pre-game expectation.
Expectation = player's season-to-date mean (>=3 prior games with a target this season), optionally scaled by team implied-points ratio (line-adjusted).
Effect = (sum actual / sum expected in weather games) / (same in normal outdoor games) - 1; 95% CI = bootstrap over games.
Rows come from rec_games.parquet (players with >=1 target in the game; zero-target games are missing in both weather and normal groups).
Weather labels: research/rain_props/wx_games.csv via hist_effects.labels (+ cold = temp<=25F dry, f_bad = rain or wind15).
  python -I research/wx_rec/hist.py  -> hist.json, prints table
"""
import json, pathlib, sys
import numpy as np, pandas as pd
HERE = pathlib.Path(__file__).parent; ROOT = HERE.parents[1]
sys.path.insert(0, str(ROOT / "research/rain_props"))
from hist_effects import labels, team_imp_all
rng = np.random.default_rng(11)
ST = ["tgt", "rec", "yds", "td", "yac", "ay", "deep", "rec_deep", "yds_deep", "short", "rec_short", "yds_short", "midr", "rec_midr", "mid", "rz", "ez", "long", "tsh",
      "is_drop", "is_contested_ball", "is_catchable_ball"]


def load():
    R = pd.read_parquet(HERE / "rec_games.parquet")
    R = R[R.season_type.isin(["REG", "POST"]) & R.position.isin(["WR", "TE", "RB"])].copy()
    R["tsh"] = R.tgt / R.team_att
    R = R.sort_values(["pid", "season", "week"])
    g = R.groupby(["pid", "season"])
    for c in ST:
        R["e_" + c] = g[c].transform(lambda s: s.shift().expanding().mean())
    R["n_prior"] = g.cumcount()
    R = R[R.n_prior >= 3].copy()
    # team rank by expected targets
    R["rk"] = R.groupby(["game_id", "team", "position"]).e_tgt.rank(ascending=False, method="first")
    R["adot"] = R.e_ay / R.e_tgt; R["midsh"] = R.e_mid / R.e_tgt; R["deepsh"] = R.e_deep / R.e_tgt
    P = pd.read_parquet("/home/claude/sa_raw/players.parquet", columns=["gsis_id", "rookie_season", "draft_year"])
    R = R.merge(P.rename(columns={"gsis_id": "pid"}), on="pid", how="left")
    R["rookie"] = (R.rookie_season == R.season) | (R.draft_year == R.season)
    G = pd.read_csv("/home/claude/rpdata/games.csv")
    dome_home = G[G.season >= 2009].groupby("home_team").roof.agg(lambda s: (s.isin(["dome", "closed"])).mean() > 0.5)
    R["dome_team"] = R.team.map(dome_home).fillna(False)
    R["is_home"] = R.team == R.home_team
    W = pd.read_csv(ROOT / "research/rain_props/wx_games.csv")
    L = labels(W); W = pd.concat([W, L], axis=1)
    snow = L.snow
    W["cold"] = (W.temp <= 25) & (W.precip_mm < 0.5) & ~snow
    W["cold_any"] = (W.temp <= 25)
    W["rain_or_wind15"] = L.bad_any
    W["rain_cold"] = (W.precip_mm >= 2) & ~snow & (W.temp < 45)
    W["rain_warm"] = (W.precip_mm >= 2) & ~snow & (W.temp >= 60)
    flags = list(L.columns) + ["cold", "cold_any", "rain_or_wind15", "rain_cold", "rain_warm"]
    R = R.merge(W[["game_id", "spread_line", "total_line", "temp", "wind", "precip_mm"] + flags], on="game_id")
    R = R.merge(team_imp_all(), on=["game_id", "team"], how="left"); R["imp_ratio"] = R.imp_ratio.fillna(1.0)
    R["fav"] = np.where(R.is_home, R.spread_line, -R.spread_line)  # >0 = team favored
    R["era"] = pd.cut(R.season, [2008, 2015, 2020, 2026], labels=["09-15", "16-20", "21-25"])
    return R, flags


def effect(x, stat, grp, adj=True, B=300, den=None):
    """ratio-of-sums effect. den: use another stat as the denominator (e.g. rec per tgt) -> rate effect"""
    x = x[x["e_" + stat].notna()]
    e = x["e_" + stat] * (x.imp_ratio if adj and den is None else 1)
    z = pd.DataFrame({"g": x.game_id, "a": x[stat], "e": e, "w": x[grp], "n": x["normal"]})
    if den:
        z["da"] = x[den]; z["de"] = x["e_" + den]
    gb = lambda m: z[m].groupby("g").sum(numeric_only=True)
    gn, gw = gb(z.n), gb(z.w)
    if len(gw) < 8 or gw.e.sum() <= 0:
        return None
    cols = ["a", "e"] + (["da", "de"] if den else [])
    An, Aw = gn[cols].to_numpy(float), gw[cols].to_numpy(float)
    def r(M):
        s = M.sum(0) if M.ndim == 2 else M.sum(1)
        v = s[..., 0] / s[..., 1]
        if den:
            v = v / (s[..., 2] / s[..., 3])
        return v
    base = r(Aw) / r(An) - 1
    iw = rng.integers(0, len(Aw), (B, len(Aw))); i_n = rng.integers(0, len(An), (B, len(An)))
    bs = r(Aw[iw]) / r(An[i_n]) - 1
    lo, hi = np.nanpercentile(bs, [2.5, 97.5])
    return {"eff": round(100 * base, 1), "lo": round(100 * lo, 1), "hi": round(100 * hi, 1), "games": len(gw), "rows": int(z.w.sum())}


def underrate(x, stat, grp, k=1.0):
    """share of rows finishing below k * expectation (line-adj), weather vs normal"""
    x = x[x["e_" + stat].notna()]
    u = x[stat] < k * x["e_" + stat] * x.imp_ratio
    return round(100 * u[x[grp]].mean(), 1), round(100 * u[x["normal"]].mean(), 1)


SUBS = {
    "WR": lambda R: (R.position == "WR") & (R.e_tgt >= 4),
    "WR1": lambda R: (R.position == "WR") & (R.rk == 1) & (R.e_tgt >= 5),
    "WR2": lambda R: (R.position == "WR") & (R.rk == 2) & (R.e_tgt >= 4),
    "WR3": lambda R: (R.position == "WR") & (R.rk == 3) & (R.e_tgt >= 2.5),
    "WR_deep(aDOT>=13)": lambda R: (R.position == "WR") & (R.e_tgt >= 4) & (R.adot >= 13),
    "WR_mid(aDOT9-13)": lambda R: (R.position == "WR") & (R.e_tgt >= 4) & (R.adot >= 9) & (R.adot < 13),
    "WR_short(aDOT<9)": lambda R: (R.position == "WR") & (R.e_tgt >= 4) & (R.adot < 9),
    "WR_slotish(mid>=30%)": lambda R: (R.position == "WR") & (R.e_tgt >= 4) & (R.midsh >= 0.30),
    "WR_outside(mid<15%)": lambda R: (R.position == "WR") & (R.e_tgt >= 4) & (R.midsh < 0.15),
    "WR_bigplay(long>=30)": lambda R: (R.position == "WR") & (R.e_tgt >= 4) & (R.e_long >= 30),
    "WR_rookie": lambda R: (R.position == "WR") & (R.e_tgt >= 4) & R.rookie,
    "WR_domeTeam_away": lambda R: (R.position == "WR") & (R.e_tgt >= 4) & R.dome_team & ~R.is_home,
    "WR_fav7": lambda R: (R.position == "WR") & (R.e_tgt >= 4) & (R.fav >= 7),
    "WR_dog7": lambda R: (R.position == "WR") & (R.e_tgt >= 4) & (R.fav <= -7),
    "TE": lambda R: (R.position == "TE") & (R.e_tgt >= 3),
    "TE1": lambda R: (R.position == "TE") & (R.rk == 1) & (R.e_tgt >= 4),
    "TE_short(aDOT<7)": lambda R: (R.position == "TE") & (R.e_tgt >= 3) & (R.adot < 7),
    "TE_seam(aDOT>=8)": lambda R: (R.position == "TE") & (R.e_tgt >= 3) & (R.adot >= 8),
    "TE_domeTeam_away": lambda R: (R.position == "TE") & (R.e_tgt >= 3) & R.dome_team & ~R.is_home,
    "RB": lambda R: (R.position == "RB") & (R.e_tgt >= 2.5),
}
GRPS = ["rain", "heavy_rain", "rain_wind10", "rain_calm", "rain_cold", "rain_warm", "light_rain", "wind15any", "wind20", "snow", "cold", "rain_or_wind15"]
STATS_MAIN = ["tgt", "tsh", "rec", "yds", "td", "long", "yac", "ay", "deep", "rec_deep", "short", "rec_short", "rz", "ez"]


def main():
    R, flags = load()
    R.to_parquet(HERE / "_rows.parquet", index=False)   # all seasons incl. 2026 (roles for market test / week apply)
    if "--rows" in sys.argv:
        return
    R = R[R.season <= 2025]
    out = {}
    for sname, f in SUBS.items():
        x = R[f(R)]
        for g in GRPS:
            for st in STATS_MAIN:
                r = effect(x, st, g)
                if r is None:
                    continue
                if st in ("rec", "yds", "td", "tgt", "long") and g in ("rain", "rain_wind10", "wind15any", "snow", "rain_or_wind15", "cold"):
                    r["era"] = {str(e): (effect(x[x.era == e], st, g, B=60) or {}).get("eff") for e in ["09-15", "16-20", "21-25"]}
                    r["under_w_n"] = underrate(x, st, g)
                out[f"{sname}|{st}|{g}"] = r
            # rates: catch rate, yds/target, yac/rec, catch rate deep/short
            for nm, st, den in [("catch_rate", "rec", "tgt"), ("yds_per_tgt", "yds", "tgt"), ("yac_per_rec", "yac", "rec"), ("deep_catch_rate", "rec_deep", "deep"),
                                ("short_catch_rate", "rec_short", "short"), ("td_per_rz", "td", "rz")]:
                r = effect(x, st, g, den=den)
                if r:
                    out[f"{sname}|{nm}|{g}"] = r
        print(sname, "done", flush=True)
    # FTN 2022-25: drops / contested / catchable per target
    x = R[(R.season >= 2022) & R.position.isin(["WR", "TE"]) & (R.e_tgt >= 3)]
    for g in ["rain", "rain_or_wind15", "wind15any", "snow", "cold"]:
        for st in ["is_drop", "is_contested_ball", "is_catchable_ball"]:
            r = effect(x, st, g, den="tgt")
            if r:
                out[f"WRTE22|{st}_per_tgt|{g}"] = r
    json.dump(out, open(HERE / "hist.json", "w"), indent=0)


if __name__ == "__main__":
    main()
