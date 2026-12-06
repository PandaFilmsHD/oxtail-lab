"""Build in-game snapshots from nflverse play-by-play (2016-2026, regular season + playoffs).

usage: python -I research/live_pace/build.py RAW_DIR WORK_DIR
  RAW_DIR  : downloaded pbp_YYYY.parquet, stats_player_week_YYYY.csv (untrusted data dir)
  WORK_DIR : where snapshot parquet files go (not in the repo)

Writes WORK_DIR/team_snaps.parquet   one row per game x checkpoint (every 5 game-minutes, 55..5 minutes left)
       WORK_DIR/plays_2025p.parquet  2025+ plays (used for Kalshi wall-clock matching), games.parquet
       WORK_DIR/player_snaps.parquet one row per player x game x checkpoint (end Q1, half, end Q3)
"""
import sys, re
from pathlib import Path
import numpy as np
import pandas as pd

FIX = {"OAK": "LV", "SD": "LAC", "STL": "LA"}
CHECK = list(range(3300, 0, -300))            # seconds left
COLS = ["game_id", "season", "season_type", "week", "home_team", "away_team", "posteam", "defteam", "game_seconds_remaining", "qtr",
        "total_home_score", "total_away_score", "play_type", "rush", "pass", "qb_kneel", "qb_spike", "yards_gained", "epa", "success",
        "interception", "fumble_lost", "sack", "yardline_100", "fixed_drive", "touchdown", "td_team", "return_touchdown",
        "time_of_day", "roof", "wind", "temp", "weather", "total_line", "spread_line", "home_score", "away_score",
        "passer_player_id", "rusher_player_id", "receiver_player_id", "passing_yards", "rushing_yards", "receiving_yards",
        "complete_pass", "pass_attempt", "rush_attempt", "two_point_attempt", "special_teams_play", "play_deleted"]


def load(RAW):
    P = []
    for f in sorted(RAW.glob("pbp_*.parquet")):
        d = pd.read_parquet(f, columns=COLS)
        P.append(d); print(f.name, len(d), flush=True)
    P = pd.concat(P, ignore_index=True)
    for c in ("home_team", "away_team", "posteam", "defteam", "td_team"):
        P[c] = P[c].map(lambda x: FIX.get(x, x))
    P = P[P.game_seconds_remaining.notna()].copy()
    P["order"] = np.arange(len(P))
    return P


def game_meta(P):
    g = P.groupby("game_id").agg(season=("season", "first"), week=("week", "first"), stype=("season_type", "first"), home=("home_team", "first"),
                                 away=("away_team", "first"), total_line=("total_line", "first"), spread_line=("spread_line", "first"),
                                 home_score=("home_score", "first"), away_score=("away_score", "first"), roof=("roof", "first"),
                                 wind=("wind", "first"), temp=("temp", "first"), weather=("weather", "first"),
                                 last_qtr=("qtr", "max")).reset_index()
    w = g.weather.fillna("").str.lower()
    g["indoor"] = g.roof.isin(["dome", "closed"]).astype(int)
    tw = pd.to_numeric(w.str.extract(r"wind:\s*[a-z]*\s*(\d+)\s*mph")[0], errors="coerce")
    g["wind"] = pd.to_numeric(g.wind, errors="coerce").fillna(tw).fillna(0)
    g.loc[g.indoor == 1, "wind"] = 0
    g["rain"] = (w.str.contains(r"rain|shower|snow|drizzle|sleet|storm") & ~w.str.contains(r"no rain|0% chance|chance of rain 0") & (g.indoor == 0)).astype(int)
    # better precip flag where research/rain_props/wx_games.csv covers the game (passed through env by caller if present)
    wx = Path(__file__).resolve().parents[1] / "rain_props" / "wx_games.csv"
    if wx.exists():
        W = pd.read_csv(wx, usecols=["game_id", "precip_mm", "wind"]).rename(columns={"wind": "wx_wind"})
        g = g.merge(W, on="game_id", how="left")
        has = g.precip_mm.notna() & (g.indoor == 0)
        g.loc[has, "rain"] = (g.loc[has, "precip_mm"] >= 1.0).astype(int)
    return g


def team_feats(pl, home, away, gs_cut):
    """box-score style features from plays that started before gs_cut seconds left. pl = one game's plays (numpy-friendly frame)."""
    b = pl[pl.game_seconds_remaining > gs_cut]
    off = b[((b["rush"] == 1) | (b["pass"] == 1)) & (b.qb_kneel != 1) & (b.qb_spike != 1) & (b.play_deleted != 1) & (b.two_point_attempt != 1)]
    out = {}
    for side, tm in (("h", home), ("a", away)):
        o = off[off.posteam == tm]
        out[side + "_plays"] = len(o)
        out[side + "_yds"] = float(o.yards_gained.fillna(0).sum())
        out[side + "_epa"] = float(o.epa.fillna(0).sum())
        out[side + "_succ"] = float(o.success.fillna(0).sum())
        out[side + "_to"] = int(((b.posteam == tm) & ((b.interception == 1) | (b.fumble_lost == 1))).sum())
        out[side + "_sacks"] = int(o.sack.fillna(0).sum())     # sacks TAKEN by this offense
        dr = b[(b.posteam == tm) & b.fixed_drive.notna()]
        rz = dr[(dr.yardline_100 <= 20) & dr.play_type.isin(["run", "pass"])].fixed_drive.nunique()
        out[side + "_rz"] = int(rz)
        # short fields: drives that started inside the opponent 40, and points scored by this team on those drives
        sf_pts = 0.0
        if len(dr):
            first = dr[dr.play_type.isin(["run", "pass"])].groupby("fixed_drive").yardline_100.first()
            short = set(first[first <= 40].index)
            sc = "total_home_score" if side == "h" else "total_away_score"
            scv = b[sc].ffill().fillna(0).values
            pos = {k: i for i, k in enumerate(b.index)}
            for d_, x in b[(b.posteam == tm) & b.fixed_drive.isin(short)].groupby("fixed_drive"):
                i0, i1 = pos[x.index[0]], pos[x.index[-1]]
                sf_pts += max(0.0, scv[i1] - (scv[i0 - 1] if i0 > 0 else 0))
        out[side + "_sfpts"] = float(sf_pts)
        # non-offensive TDs scored by this team (defense / special teams)
        out[side + "_nonoff_td"] = int(((b.td_team == tm) & (b.touchdown == 1) & ((b.posteam != tm) | (b.return_touchdown == 1))).sum())
    last = b.iloc[-1] if len(b) else None
    hs = float(b.total_home_score.ffill().fillna(0).iloc[-1]) if len(b) else 0.0
    as_ = float(b.total_away_score.ffill().fillna(0).iloc[-1]) if len(b) else 0.0
    out["hs"], out["as"] = hs, as_
    out["wall"] = last.time_of_day if last is not None else None
    return out


def build_team(P, G):
    rows = []
    Gi = G.set_index("game_id")
    for n, (gid, pl) in enumerate(P.sort_values("order").groupby("game_id", sort=False)):
        if gid not in Gi.index:
            continue
        m = Gi.loc[gid]
        if pd.isna(m.total_line) or pd.isna(m.home_score):
            continue
        for T in CHECK:
            f = team_feats(pl, m.home, m.away, T)
            f.update(game_id=gid, T=T)
            rows.append(f)
        if n % 500 == 0:
            print("team", n, flush=True)
    S = pd.DataFrame(rows).merge(G, on="game_id", how="left")
    S["hrem"] = S.home_score - S.hs; S["arem"] = S.away_score - S["as"]
    return S


def player_base(RAW):
    S = []
    for f in sorted(RAW.glob("stats_player_week_*.csv")):
        S.append(pd.read_csv(f, low_memory=False))
    S = pd.concat(S, ignore_index=True)
    S = S[S.season_type == "REG"].copy()
    for c in ("rushing_yards", "receiving_yards", "passing_yards", "carries", "targets", "attempts"):
        S[c] = pd.to_numeric(S.get(c), errors="coerce").fillna(0)
    S = S.sort_values(["player_id", "season", "week"])
    a = 1 - 0.5 ** (1 / 6)     # same weights as scripts/fit_live.py
    B = S[["player_id", "season", "week", "position"]].copy()
    for st, col in (("rush_yds", "rushing_yards"), ("rec_yds", "receiving_yards"), ("pass_yds", "passing_yards"),
                    ("car", "carries"), ("tgt", "targets"), ("att", "attempts")):
        B["b_" + st] = S.groupby("player_id")[col].transform(lambda s: s.ewm(alpha=a, adjust=True).mean().shift(1))
    B["n"] = S.groupby("player_id").cumcount()
    return B


def build_players(P, G, B):
    """per player-game at end Q1 / half / end Q3: so far and rest-of-game yards + usage + efficiency."""
    Q = P[((P["rush"] == 1) | (P["pass"] == 1)) & (P.two_point_attempt != 1) & (P.play_deleted != 1)].copy()
    Q = Q[Q.season_type == "REG"]
    parts = {
        "rush_yds": Q[Q.rusher_player_id.notna()].assign(pid=lambda d: d.rusher_player_id, v=lambda d: d.rushing_yards.fillna(0), u=1.0,
                                                         e=lambda d: d.epa.fillna(0)),
        "rec_yds": Q[Q.receiver_player_id.notna()].assign(pid=lambda d: d.receiver_player_id, v=lambda d: d.receiving_yards.fillna(0), u=1.0,
                                                          e=lambda d: d.epa.fillna(0)),
        "pass_yds": Q[Q.passer_player_id.notna() & (Q.pass_attempt == 1)].assign(pid=lambda d: d.passer_player_id, v=lambda d: d.passing_yards.fillna(0),
                                                                                  u=1.0, e=lambda d: d.epa.fillna(0)),
    }
    # team context per game x checkpoint
    tm = Q.assign(off=1)
    out = []
    for st, df in parts.items():
        for T in (2700, 1800, 900):
            bef = df[df.game_seconds_remaining > T].groupby(["game_id", "pid", "posteam"]).agg(so_far=("v", "sum"), use=("u", "sum"), epa=("e", "sum")).reset_index()
            aft = df[df.game_seconds_remaining <= T].groupby(["game_id", "pid", "posteam"]).agg(rem=("v", "sum")).reset_index()
            j = bef.merge(aft, on=["game_id", "pid", "posteam"], how="outer").fillna({"so_far": 0, "use": 0, "epa": 0, "rem": 0})
            tb = tm[tm.game_seconds_remaining > T].groupby(["game_id", "posteam"]).agg(t_plays=("off", "sum"), t_yds=("yards_gained", "sum"),
                                                                                       t_pass=("pass", "sum")).reset_index()
            j = j.merge(tb, on=["game_id", "posteam"], how="left")
            j["T"], j["stat"] = T, st
            out.append(j)
    J = pd.concat(out, ignore_index=True)
    J = J.merge(G[["game_id", "season", "week", "home", "away", "total_line", "spread_line", "indoor", "wind", "rain"]], on="game_id", how="left")
    J = J.merge(B, left_on=["pid", "season", "week"], right_on=["player_id", "season", "week"], how="inner")
    return J


def main():
    RAW, WORK = Path(sys.argv[1]), Path(sys.argv[2])
    WORK.mkdir(parents=True, exist_ok=True)
    P = load(RAW)
    G = game_meta(P)
    G.to_parquet(WORK / "games.parquet")
    P[["game_id", "order", "game_seconds_remaining", "qtr", "time_of_day", "total_home_score", "total_away_score"]].to_parquet(WORK / "plays_slim.parquet")
    # keep the full trimmed play table for wall-clock feature rebuilds (Kalshi)
    P[P.season >= 2025].to_parquet(WORK / "plays_2025p.parquet")
    B = player_base(RAW)
    J = build_players(P, G, B)
    J.to_parquet(WORK / "player_snaps.parquet"); print("player snaps", len(J), flush=True)
    S = build_team(P, G)
    S.to_parquet(WORK / "team_snaps.parquet"); print("team snaps", len(S))


if __name__ == "__main__":
    main()
