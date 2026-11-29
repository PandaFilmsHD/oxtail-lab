"""Scheme matchup layer for the v2 prop projections -> data/scheme.json.

What each defense does this season (prior weeks, shrunk toward league average):
  blitz rate and pressure rate on dropbacks, defenders in the box and 8+ man boxes on runs  (FTN charting, free on nflverse)
Last season's man coverage rate per defense, and each receiver's target share vs man minus vs zone
  (nflverse participation; this season's coverage data isn't public, so last season is the honest stand-in)

Backtest (train on 3 of 2022-25, test the 4th, all 4 ways; on top of the v2 model as an offset):
  kept only what helped in 3+ of 4 seasons:
    RB rush yds  blitz/pressure  -0.42% MAE (4/4)    QB pass yds blitz -0.28% (3/4)   QB rush yds blitz -0.30% (3/4)
    TE rec yds   man coverage    -0.41% (3/4)         QB pass TDs box   -0.22% (3/4)   QB rush TDs box (4/4)   WR TDs man (4/4)
  tested and NOT kept (no gain or worse out of sample): pace (sec/play), pass rate over expected, play action,
  screens, motion/no-huddle, and blitz/man for WR and RB catches/yards.
Coefficients come from /home/claude/sch (stagec_fit.json), refit on 2022-25.
"""
import io, json, pathlib, re, sys
import numpy as np, pandas as pd, requests

ROOT = pathlib.Path(__file__).resolve().parent.parent
SEASON = int(json.loads((ROOT / "config.json").read_text())["season"])
REL = "https://github.com/nflverse/nflverse-data/releases/download"
FIX = {"OAK": "LV", "SD": "LAC", "STL": "LA", "LAR": "LA"}
# each input is clamped to the 1st-99th percentile seen in 2022-25 (MIN's 2026 blitz rate is ~2x the most extreme training defense)
CLIP = {"d_blitz": [-0.91, 1.68], "d_press": [-0.48, 0.56], "d_box": [-0.46, 0.34], "d_heavy": [-0.9, 1.17], "d_man_prev": [-1.5, 1.5], "sp_man_x": [-3.0, 3.0]}
K = dict(blitz=100, press=100, box=80, heavy=80)
FIT = {
    "pass_yds|QB": {"cols": ["d_blitz", "d_press"], "b": [0.0284, 0.0239]},
    "rush_yds|QB": {"cols": ["d_blitz", "d_press"], "b": [-0.1099, -0.0029]},
    "rush_yds|RB": {"cols": ["d_blitz", "d_press"], "b": [-0.0624, -0.1251]},
    "rec_yds|TE": {"cols": ["d_man_prev", "sp_man_x"], "b": [-0.0072, -0.0061]},
    "pass_tds|QB": {"cols": ["d_box", "d_heavy"], "b": [0.0361, 0.0969]},
    "td|WR": {"cols": ["d_man_prev", "sp_man_x"], "b": [-0.045, 0.1004]},
    "td|QB": {"cols": ["d_box", "d_heavy"], "b": [0.5007, -0.2317]},
}


def get(url):
    r = requests.get(url, timeout=300); r.raise_for_status(); return r.content


def key(n):
    return "".join(ch for ch in (n or "").lower() if ch.isalnum())


def main():
    pbp = pd.read_csv(io.BytesIO(get(f"{REL}/pbp/play_by_play_{SEASON}.csv.gz")), compression="gzip", low_memory=False,
                      usecols=["game_id", "play_id", "week", "season_type", "posteam", "defteam", "play_type", "qb_dropback", "sack", "qb_hit"])
    pbp = pbp[(pbp.season_type == "REG") & pbp.play_type.isin(["pass", "run"]) & pbp.defteam.notna()]
    ftn = pd.read_parquet(io.BytesIO(get(f"{REL}/ftn_charting/ftn_charting_{SEASON}.parquet")))[["nflverse_game_id", "nflverse_play_id", "n_blitzers", "n_defense_box"]]
    P = pbp.merge(ftn.rename(columns={"nflverse_game_id": "game_id", "nflverse_play_id": "play_id"}), on=["game_id", "play_id"], how="left")
    P["defteam"] = P.defteam.replace(FIX)
    db = P.qb_dropback == 1; ru = P.play_type == "run"
    P["blitz"] = np.where(db & P.n_blitzers.notna(), (P.n_blitzers > 0).astype(float), np.nan)
    P["press"] = np.where(db, ((P.sack == 1) | (P.qb_hit == 1)).astype(float), np.nan)
    P["box"] = np.where(ru & P.n_defense_box.notna(), P.n_defense_box, np.nan)
    P["heavy"] = np.where(ru & P.n_defense_box.notna(), (P.n_defense_box >= 8).astype(float), np.nan)
    lg = {c: float(P[c].mean()) for c in K}
    teams = {}
    for tm, g in P.groupby("defteam"):
        teams[tm] = {c: round(float((g[c].sum() + K[c] * lg[c]) / (g[c].count() + K[c])), 4) for c in K}
    # last season: man rate per defense + receiver man/zone target-share split
    players, lg_man = {}, None
    try:
        pp = pd.read_parquet(io.BytesIO(get(f"{REL}/pbp_participation/pbp_participation_{SEASON - 1}.parquet")))[["nflverse_game_id", "play_id", "defense_man_zone_type"]]
        pl = pd.read_csv(io.BytesIO(get(f"{REL}/pbp/play_by_play_{SEASON - 1}.csv.gz")), compression="gzip", low_memory=False,
                         usecols=["game_id", "play_id", "season_type", "posteam", "defteam", "qb_dropback", "pass_attempt", "receiver_player_id"])
        pl = pl[(pl.season_type == "REG") & (pl.qb_dropback == 1)].merge(pp.rename(columns={"nflverse_game_id": "game_id"}), on=["game_id", "play_id"])
        pl = pl[pl.defense_man_zone_type.isin(["MAN_COVERAGE", "ZONE_COVERAGE"])]
        pl["man"] = (pl.defense_man_zone_type == "MAN_COVERAGE").astype(float)
        pl["defteam"] = pl.defteam.replace(FIX); pl["posteam"] = pl.posteam.replace(FIX)
        lg_man = float(pl.man.mean())
        for tm, g in pl.groupby("defteam"):
            teams.setdefault(tm, {})["man_prev"] = round(float(g.man.mean()), 4)
        x = pl[pl.pass_attempt == 1]
        T = x.groupby(["posteam", "man"]).size().unstack(fill_value=0)
        t = x[x.receiver_player_id.notna()].groupby(["receiver_player_id", "posteam", "man"]).size().unstack(fill_value=0).reset_index()
        t = t.rename(columns={0.0: "t0", 1.0: "t1"}); t["T0"] = t.posteam.map(T[0.0]); t["T1"] = t.posteam.map(T[1.0])
        t = t.groupby("receiver_player_id")[["t0", "t1", "T0", "T1"]].sum()
        sh = (t.t0 + t.t1) / (t.T0 + t.T1); k = 20.0
        t["sp"] = (t.t1 + k * sh) / (t.T1 + k) - (t.t0 + k * sh) / (t.T0 + k)
        names = pd.read_csv(io.BytesIO(get(f"{REL}/players/players.csv")), low_memory=False, usecols=["gsis_id", "display_name"]).dropna()
        nm = dict(zip(names.gsis_id, names.display_name))
        for pid, v in t.sp.items():
            if pid in nm and (t.t0[pid] + t.t1[pid]) >= 10:
                players[key(nm[pid])] = round(float(v), 4)
    except Exception as ex:
        print("fit_scheme: last-season coverage unavailable:", ex)
    out = {"season": SEASON, "through_week": int(P.week.max()), "lg": dict(lg, man_prev=lg_man), "teams": teams, "players": players, "fit": FIT, "clip": CLIP,
           "cap": [0.9, 1.1]}
    (ROOT / "data" / "scheme.json").write_text(json.dumps(out, separators=(",", ":")))
    top = sorted(teams.items(), key=lambda kv: -kv[1].get("blitz", 0))[:3]
    print(f"fit_scheme: {len(teams)} defenses through week {out['through_week']}, {len(players)} receivers; most blitz: {[(a, b['blitz']) for a, b in top]}")


if __name__ == "__main__":
    main()
