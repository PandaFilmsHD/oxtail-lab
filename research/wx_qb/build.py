"""Build team-game passing features from nflverse pbp 2009-2026 -> tg.parquet (one row per game x offense).
pbp 2009-17 from /home/claude/wxrec_raw, 2018-26 from /home/claude/sa_raw; FTN charting (2022+) merged for PA/screen/pocket/throwaway.
  python -I research/wx_qb/build.py
"""
import pathlib, sys
import numpy as np, pandas as pd
HERE = pathlib.Path(__file__).parent
COLS = ["game_id", "season", "season_type", "week", "posteam", "defteam", "home_team", "away_team", "play_id", "qtr", "down", "ydstogo", "game_half",
        "qb_dropback", "qb_scramble", "qb_spike", "qb_kneel", "sack", "complete_pass", "incomplete_pass", "interception", "pass_touchdown", "passing_yards",
        "air_yards", "yards_after_catch", "first_down_pass", "passer_player_id", "rusher_player_id", "rushing_yards", "rush_attempt", "fumbled_1_player_id",
        "fumble_lost", "cpoe", "cp", "epa", "xpass", "pass_oe", "shotgun", "no_huddle", "pass_location", "qb_hit", "score_differential", "wp",
        "half_seconds_remaining", "play_type", "two_point_attempt", "rush_touchdown", "pass"]


def src(y):
    return pathlib.Path("/home/claude/wxrec_raw" if y <= 2017 else "/home/claude/sa_raw") / f"pbp_{y}.parquet"


def one(y):
    import pyarrow.parquet as pq
    have = set(pq.read_schema(src(y)).names)
    p = pd.read_parquet(src(y), columns=[c for c in COLS if c in have])
    p = p[p.posteam.notna() & (p.two_point_attempt.fillna(0) == 0)]
    ftn = None
    if y >= 2022:
        f = pd.read_parquet(f"/home/claude/sa_raw/ftn_{y}.parquet")
        f = f.rename(columns={"nflverse_game_id": "game_id", "nflverse_play_id": "play_id"})
        f["play_id"] = pd.to_numeric(f.play_id, errors="coerce")
        keep = ["is_play_action", "is_screen_pass", "is_qb_out_of_pocket", "is_throw_away", "is_interception_worthy", "is_drop", "is_catchable_ball", "n_blitzers", "n_pass_rushers"]
        f = f[["game_id", "play_id"] + keep].drop_duplicates(["game_id", "play_id"])
        p = p.merge(f, on=["game_id", "play_id"], how="left")
    db = (p.qb_dropback == 1) & (p.qb_spike.fillna(0) == 0)
    att = (p.complete_pass == 1) | (p.incomplete_pass == 1) | (p.interception == 1)
    att &= p.qb_spike.fillna(0) == 0
    # main QB per team-game = most dropbacks
    pid = p.passer_player_id.where(db)
    main = p[db & pid.notna()].groupby(["game_id", "posteam"]).passer_player_id.agg(lambda s: s.value_counts().index[0]).rename("qb_id")
    p = p.merge(main, on=["game_id", "posteam"], how="left")
    db = (p.qb_dropback == 1) & (p.qb_spike.fillna(0) == 0)
    att = ((p.complete_pass == 1) | (p.incomplete_pass == 1) | (p.interception == 1)) & (p.qb_spike.fillna(0) == 0)
    ay = p.air_yards
    neutral = (p.wp.between(0.2, 0.8)) & (p.down.isin([1, 2])) & (p.half_seconds_remaining > 120)
    trail = p.score_differential <= -8
    lead = p.score_differential >= 8
    isq = p.passer_player_id == p.qb_id
    scr = p.qb_scramble == 1
    d = pd.DataFrame({
        "game_id": p.game_id, "season": p.season, "week": p.week, "stype": p.season_type, "team": p.posteam, "opp": p.defteam,
        "home": (p.posteam == p.home_team).astype(int), "qb_id": p.qb_id,
        "db": db.astype(int), "qb_db": (db & isq).astype(int), "att": att.astype(int), "cmp": (p.complete_pass == 1).astype(int),
        "pyds": np.where(att, p.passing_yards.fillna(0), 0), "ptd": (p.pass_touchdown == 1).astype(int), "int": (p.interception == 1).astype(int),
        "sack": ((p.sack == 1) & db).astype(int), "scr": scr.astype(int), "scr_yds": np.where(scr, p.rushing_yards.fillna(0), 0),
        "qb_rush": ((p.rush_attempt == 1) & (p.rusher_player_id == p.qb_id) & ~scr & (p.qb_kneel.fillna(0) == 0)).astype(int),
        "qb_rush_yds": np.where((p.rusher_player_id == p.qb_id) & (p.rush_attempt == 1) & (p.qb_kneel.fillna(0) == 0), p.rushing_yards.fillna(0), 0),
        "qb_rtd": ((p.rusher_player_id == p.qb_id) & (p.rush_touchdown == 1)).astype(int),
        "qb_fum": (p.fumbled_1_player_id == p.qb_id).astype(int), "qb_fuml": ((p.fumbled_1_player_id == p.qb_id) & (p.fumble_lost == 1)).astype(int),
        "ay_att": (att & ay.notna()).astype(int), "ay": np.where(att, ay.fillna(0), 0),
        "deep_att": (att & (ay >= 20)).astype(int), "deep_cmp": ((p.complete_pass == 1) & (ay >= 20)).astype(int),
        "mid_att": (att & ay.between(10, 19.9)).astype(int), "mid_cmp": ((p.complete_pass == 1) & ay.between(10, 19.9)).astype(int),
        "sh_att": (att & (ay < 10)).astype(int), "sh_cmp": ((p.complete_pass == 1) & (ay < 10)).astype(int),
        "bh_att": (att & (ay <= 0)).astype(int),
        "yac": np.where(p.complete_pass == 1, p.yards_after_catch.fillna(0), 0),
        "pfd": ((p.first_down_pass == 1) & att).astype(int),
        "cmp_long": np.where(p.complete_pass == 1, p.passing_yards.fillna(0), 0),
        "cpoe_s": np.where(att & p.cpoe.notna(), p.cpoe, 0), "cpoe_n": (att & p.cpoe.notna()).astype(int),
        "cp_s": np.where(att & p.cp.notna(), p.cp, 0),
        "epa_db": np.where(db, p.epa.fillna(0), 0),
        "xp_n": (p.xpass.notna() & p.play_type.isin(["pass", "run"])).astype(int), "xp_s": np.where(p.xpass.notna() & p.play_type.isin(["pass", "run"]), p.xpass, 0),
        "pp_s": np.where(p.xpass.notna() & p.play_type.isin(["pass", "run"]), p["pass"].fillna(0), 0),
        "neu_n": (neutral & p.play_type.isin(["pass", "run"])).astype(int), "neu_p": (neutral & p.play_type.isin(["pass", "run"]) & (p["pass"] == 1)).astype(int),
        "tr_n": (trail & p.play_type.isin(["pass", "run"])).astype(int), "tr_p": (trail & p.play_type.isin(["pass", "run"]) & (p["pass"] == 1)).astype(int),
        "ld_n": (lead & p.play_type.isin(["pass", "run"])).astype(int), "ld_p": (lead & p.play_type.isin(["pass", "run"]) & (p["pass"] == 1)).astype(int),
        "plays": p.play_type.isin(["pass", "run"]).astype(int),
        "sg": (p.shotgun.fillna(0) == 1).astype(int) * p.play_type.isin(["pass", "run"]), "nh": (p.no_huddle.fillna(0) == 1).astype(int) * p.play_type.isin(["pass", "run"]),
        "mid_loc": (att & (p.pass_location == "middle")).astype(int), "loc_n": (att & p.pass_location.notna()).astype(int),
        "hit": ((p.qb_hit == 1) & db).astype(int),
        "h1_pyds": np.where(att & (p.qtr <= 2), p.passing_yards.fillna(0), 0), "h2_pyds": np.where(att & (p.qtr >= 3), p.passing_yards.fillna(0), 0),
        "h1_att": (att & (p.qtr <= 2)).astype(int), "h2_att": (att & (p.qtr >= 3)).astype(int),
    })
    if y >= 2022:
        for k, c in [("pa", "is_play_action"), ("scrn", "is_screen_pass"), ("oop", "is_qb_out_of_pocket"), ("ta", "is_throw_away"), ("iw", "is_interception_worthy"),
                     ("drop", "is_drop"), ("catchable", "is_catchable_ball")]:
            d[k] = (db & (p[c] == True)).astype(int)
        d["blitz"] = (db & (p.n_blitzers.fillna(0) >= 1)).astype(int)
        d["ftn_db"] = (db & p.is_play_action.notna()).astype(int)
    agg = {c: "sum" for c in d.columns if c not in ("game_id", "season", "week", "stype", "team", "opp", "home", "qb_id", "cmp_long")}
    agg.update({"season": "first", "week": "first", "stype": "first", "opp": "first", "home": "first", "qb_id": "first", "cmp_long": "max"})
    g = d.groupby(["game_id", "team"]).agg(agg).reset_index()
    return g


def main():
    out = []
    for y in range(2009, 2027):
        g = one(y); out.append(g); print(y, len(g), flush=True)
    T = pd.concat(out, ignore_index=True)
    T.to_parquet(HERE / "tg.parquet")


if __name__ == "__main__":
    main()
