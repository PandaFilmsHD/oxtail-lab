"""Build per receiver-game table from nflverse pbp 2009-2026 -> rec_games.parquet
pbp 2009-17 downloaded to /home/claude/wxrec_raw, 2018-26 in /home/claude/sa_raw.
Per receiver-game: targets, catches, yds, TDs, air yards on targets, YAC, longest catch, deep (air>=15) / short (air<5) / mid-range targets+catches+yds,
middle-of-field targets, red-zone targets (yardline<=20), end-zone targets (air>=yardline), team pass attempts (targets incl. throwaways excluded).
FTN 2022+: drops, contested targets, catchable targets.
  python -I research/wx_rec/build.py
"""
import pathlib
import numpy as np, pandas as pd
HERE = pathlib.Path(__file__).parent
COLS = ["game_id", "season", "week", "season_type", "posteam", "defteam", "home_team", "receiver_player_id", "pass_attempt", "sack", "complete_pass", "interception",
        "air_yards", "yards_after_catch", "yards_gained", "touchdown", "td_team", "pass_location", "yardline_100", "two_point_attempt", "play_id", "qtr", "score_differential", "down"]


def one(y):
    src = pathlib.Path("/home/claude/wxrec_raw" if y <= 2017 else "/home/claude/sa_raw") / f"pbp_{y}.parquet"
    p = pd.read_parquet(src, columns=COLS)
    p = p[(p.pass_attempt == 1) & (p.sack != 1) & (p.two_point_attempt != 1)]
    team = p.groupby(["game_id", "posteam"]).size().rename("team_att")
    p = p[p.receiver_player_id.notna()].copy()
    if y >= 2022:
        try:
            f = pd.read_parquet(f"/home/claude/sa_raw/ftn_{y}.parquet")
            f = f.rename(columns={"nflverse_game_id": "game_id", "nflverse_play_id": "play_id"})
            keep = [c for c in ["is_drop", "is_contested_ball", "is_catchable_ball", "is_throw_away"] if c in f]
            p = p.merge(f[["game_id", "play_id"] + keep], on=["game_id", "play_id"], how="left")
        except Exception as e:
            print("ftn", y, e)
    c = p.complete_pass.fillna(0); ay = p.air_yards
    p["rec"] = c; p["yds"] = np.where(c == 1, p.yards_gained, 0)
    p["td"] = ((p.touchdown == 1) & (p.td_team == p.posteam)).astype(int)
    p["yac"] = np.where(c == 1, p.yards_after_catch.fillna(0), 0)
    p["ay"] = ay.fillna(0)
    p["deep"] = (ay >= 15).astype(int); p["short"] = (ay < 5).astype(int); p["midr"] = ((ay >= 5) & (ay < 15)).astype(int)
    for k in ["deep", "short", "midr"]:
        p["rec_" + k] = p[k] * c; p["yds_" + k] = p[k] * p.yds
    p["mid"] = (p.pass_location == "middle").astype(int)
    p["rz"] = (p.yardline_100 <= 20).astype(int); p["rec_rz"] = p.rz * c
    p["ez"] = ((ay >= p.yardline_100 - 0.5) & (p.yardline_100 <= 30)).astype(int)
    p["tgt"] = 1
    agg = {"tgt": "sum", "rec": "sum", "yds": "sum", "td": "sum", "yac": "sum", "ay": "sum", "deep": "sum", "short": "sum", "midr": "sum",
           "rec_deep": "sum", "rec_short": "sum", "rec_midr": "sum", "yds_deep": "sum", "yds_short": "sum", "yds_midr": "sum",
           "mid": "sum", "rz": "sum", "rec_rz": "sum", "ez": "sum"}
    for k in ["is_drop", "is_contested_ball", "is_catchable_ball"]:
        if k in p:
            p[k] = p[k].fillna(False).astype(float); agg[k] = "sum"
    p["long"] = np.where(c == 1, p.yds, np.nan); agg["long"] = "max"
    g = p.groupby(["game_id", "season", "week", "season_type", "posteam", "defteam", "home_team", "receiver_player_id"]).agg(agg).reset_index()
    g["long"] = g["long"].fillna(0)
    g = g.merge(team.reset_index(), on=["game_id", "posteam"], how="left")
    print(y, len(g))
    return g


def main():
    R = pd.concat([one(y) for y in range(2009, 2027)], ignore_index=True)
    # positions from weekly stats files (gsis ids)
    W = pd.concat([pd.read_csv(f"/home/claude/rpdata/sp/w_{y}.csv", usecols=["player_id", "player_display_name", "position", "season"], low_memory=False) for y in range(2009, 2027)])
    pos = W.dropna().groupby(["player_id", "season"]).agg(position=("position", lambda s: s.mode().iloc[0]), name=("player_display_name", "first")).reset_index()
    R = R.merge(pos, left_on=["receiver_player_id", "season"], right_on=["player_id", "season"], how="left").drop(columns="player_id")
    R = R.rename(columns={"receiver_player_id": "pid", "posteam": "team", "defteam": "opp"})
    R.to_parquet(HERE / "rec_games.parquet", index=False)
    print(R.position.value_counts(dropna=False).head(8))


if __name__ == "__main__":
    main()
