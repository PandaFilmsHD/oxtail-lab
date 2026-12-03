"""Build slim play-by-play (2009-2025) + team-game and RB-game tables for the bad-weather run-game study.
Raw pbp: /home/claude/wxrb_raw/pbp_2009-2017.parquet (downloaded from nflverse releases), /home/claude/sa_raw/pbp_2018-2025.parquet.
Outputs (cache, outside repo): /home/claude/wxrb_raw/team_games.parquet, rb_games.parquet
  python -I research/wx_rb/build.py
"""
import pathlib
import numpy as np, pandas as pd
RAW = pathlib.Path("/home/claude/wxrb_raw"); SA = pathlib.Path("/home/claude/sa_raw")
COLS = ['game_id', 'season', 'week', 'season_type', 'posteam', 'defteam', 'home_team', 'away_team', 'play_type', 'rush_attempt', 'pass_attempt',
        'qb_dropback', 'qb_scramble', 'rusher_player_id', 'receiver_player_id', 'rushing_yards', 'receiving_yards', 'yards_gained', 'complete_pass',
        'run_location', 'run_gap', 'yardline_100', 'goal_to_go', 'down', 'ydstogo', 'qtr', 'game_seconds_remaining', 'score_differential', 'wp',
        'xpass', 'rush_touchdown', 'pass_touchdown', 'fumble', 'fumble_lost', 'fumbled_1_player_id', 'shotgun', 'qb_kneel', 'qb_spike', 'epa', 'success',
        'two_point_attempt', 'sack', 'first_down_rush', 'air_yards', 'aborted_play', 'drive', 'drive_time_of_possession']


def pbp(y):
    f = RAW / f"pbp_{y}.parquet" if y < 2018 else SA / f"pbp_{y}.parquet"
    d = pd.read_parquet(f, columns=COLS)
    return d[d.season_type.isin(["REG", "POST"])]


def main():
    P = pd.read_parquet(SA / "players.parquet", columns=["gsis_id", "position", "weight", "display_name"]).drop_duplicates("gsis_id").set_index("gsis_id")
    T, R = [], []
    for y in range(2009, 2026):
        d = pbp(y)
        d = d[d.posteam.notna() & (d.two_point_attempt != 1)]
        d["rpos"] = d.rusher_player_id.map(P.position)
        d["tpos"] = d.receiver_player_id.map(P.position)
        run = (d.rush_attempt == 1) & (d.qb_kneel != 1)
        d["run"] = run.astype(int)
        d["rb_run"] = (run & (d.rpos == "RB")).astype(int)
        d["qb_run"] = ((run & (d.rpos == "QB")) | (d.qb_scramble == 1)).astype(int)
        d["designed_qb"] = (run & (d.rpos == "QB") & (d.qb_scramble != 1)).astype(int)
        d["dropback"] = d.qb_dropback.fillna(0).astype(int)
        d["play"] = ((d.run == 1) | (d.dropback == 1)).astype(int)
        d["neutral"] = (d.wp.between(0.2, 0.8) & (d.qtr <= 3) & d.down.isin([1, 2])).astype(int)
        d["h2"] = (d.qtr >= 3).astype(int)
        d["xrun"] = np.where(d.xpass.notna() & (d.play == 1), 1 - d.xpass, np.nan)
        d["truerun"] = np.where(d.xpass.notna() & (d.play == 1), (d.run == 1) & (d.qb_scramble != 1), np.nan).astype(float)
        d["inside"] = (run & (d.rpos == "RB") & (d.run_location == "middle")).astype(int)
        d["outside"] = (run & (d.rpos == "RB") & d.run_location.isin(["left", "right"])).astype(int)
        d["rb_rz5"] = (run & (d.rpos == "RB") & (d.yardline_100 <= 5)).astype(int)
        d["rb_rz10"] = (run & (d.rpos == "RB") & (d.yardline_100 <= 10)).astype(int)
        d["rb_target"] = ((d.pass_attempt == 1) & (d.tpos == "RB") & (d.sack != 1)).astype(int)
        d["rb_rec"] = ((d.rb_target == 1) & (d.complete_pass == 1)).astype(int)
        d["rb_recyds"] = np.where(d.rb_rec == 1, d.receiving_yards.fillna(0), 0)
        d["pass_att"] = ((d.pass_attempt == 1) & (d.sack != 1)).astype(int)
        d["short_tgt"] = ((d.pass_att == 1) & (d.air_yards <= 0)).astype(int)
        # team-game
        g = d.groupby(["game_id", "season", "week", "posteam"])
        t = g.agg(plays=("play", "sum"), runs=("run", "sum"), rb_runs=("rb_run", "sum"), qb_runs=("qb_run", "sum"), designed_qb=("designed_qb", "sum"),
                  dropbacks=("dropback", "sum"), pass_att=("pass_att", "sum"), xrun=("xrun", "sum"), truerun=("truerun", "sum"),
                  rb_rush_yds=("rushing_yards", lambda s: s[d.loc[s.index, "rb_run"] == 1].sum()),
                  rush_yds=("rushing_yards", lambda s: s[d.loc[s.index, "run"] == 1].sum()),
                  rush_td=("rush_touchdown", lambda s: s[d.loc[s.index, "run"] == 1].sum()),
                  rb_rush_td=("rush_touchdown", lambda s: s[d.loc[s.index, "rb_run"] == 1].sum()),
                  rb_targets=("rb_target", "sum"), rb_rec=("rb_rec", "sum"), rb_recyds=("rb_recyds", "sum"), short_tgt=("short_tgt", "sum"),
                  rz5=("rb_rz5", "sum"), fumbles_lost=("fumble_lost", "sum")).reset_index()
        n = d[d.neutral == 1].groupby(["game_id", "posteam"]).agg(n_plays=("play", "sum"), n_runs=("run", "sum")).reset_index()
        h = d[d.h2 == 1].groupby(["game_id", "posteam"]).agg(h2_plays=("play", "sum"), h2_runs=("run", "sum"), h2_rb_runs=("rb_run", "sum")).reset_index()
        h1 = d[d.h2 == 0].groupby(["game_id", "posteam"]).agg(h1_plays=("play", "sum"), h1_runs=("run", "sum"), h1_rb_runs=("rb_run", "sum")).reset_index()
        # time of possession from drives
        dr = d.dropna(subset=["drive_time_of_possession"]).drop_duplicates(["game_id", "posteam", "drive"])
        def secs(s):
            try:
                m, x = str(s).split(":"); return int(m) * 60 + int(x)
            except Exception:
                return np.nan
        dr = dr.assign(top=dr.drive_time_of_possession.map(secs)).groupby(["game_id", "posteam"]).agg(top=("top", "sum"), drives=("drive", "nunique")).reset_index()
        t = t.merge(n, how="left").merge(h, how="left").merge(h1, how="left").merge(dr, how="left")
        T.append(t)
        # RB-game
        r = d[d.rb_run == 1]
        rg = r.groupby(["game_id", "season", "week", "posteam", "rusher_player_id"]).agg(
            car=("rb_run", "sum"), ryds=("rushing_yards", "sum"), rtd=("rush_touchdown", "sum"), inside=("inside", "sum"), outside=("outside", "sum"),
            in_yds=("rushing_yards", lambda s: s[r.loc[s.index, "inside"] == 1].sum()), out_yds=("rushing_yards", lambda s: s[r.loc[s.index, "outside"] == 1].sum()),
            long=("rushing_yards", "max"), r10=("rushing_yards", lambda s: (s >= 10).sum()), r20=("rushing_yards", lambda s: (s >= 20).sum()),
            rz5=("rb_rz5", "sum"), rz10=("rb_rz10", "sum"), succ=("success", "sum"), h2car=("h2", "sum"),
            stuff=("rushing_yards", lambda s: (s <= 0).sum())).reset_index().rename(columns={"posteam": "team", "rusher_player_id": "pid"})
        tg = d[d.rb_target == 1].groupby(["game_id", "posteam", "receiver_player_id"]).agg(tgt=("rb_target", "sum"), rec=("rb_rec", "sum"), recyds=("rb_recyds", "sum")).reset_index() \
            .rename(columns={"posteam": "team", "receiver_player_id": "pid"})
        fm = d[d.fumble == 1].groupby(["game_id", "fumbled_1_player_id"]).agg(fum=("fumble", "sum"), fuml=("fumble_lost", "sum")).reset_index().rename(columns={"fumbled_1_player_id": "pid"})
        rb = rg.merge(tg, how="outer", on=["game_id", "team", "pid"])
        rb["season"] = rb.season.fillna(y); rb["week"] = rb.game_id.str[5:7].astype(int)
        rb = rb[rb.pid.map(P.position) == "RB"].merge(fm, how="left", on=["game_id", "pid"])
        R.append(rb.fillna({c: 0 for c in rb.columns if c not in ("game_id", "team", "pid", "long")}))
        print(y, len(t), len(rb))
    T = pd.concat(T); R = pd.concat(R)
    R["weight"] = R.pid.map(P.weight); R["name"] = R.pid.map(P.display_name)
    T.to_parquet(RAW / "team_games.parquet"); R.to_parquet(RAW / "rb_games.parquet")


if __name__ == "__main__":
    main()
