"""Build team-game scoring/kicking table from nflverse pbp 2009-2026 (+ games.csv lines) -> tg.parquet, gm.parquet
pbp 2009-17 from /home/claude/wxs_raw, 2018-26 from /home/claude/sa_raw.  Run with python -I.
"""
import pathlib, numpy as np, pandas as pd
HERE = pathlib.Path("/home/claude/oxtail-lab/research/wx_score")
COLS = ['game_id', 'season', 'week', 'season_type', 'qtr', 'home_team', 'away_team', 'posteam', 'defteam', 'play_type', 'field_goal_result', 'kick_distance',
        'extra_point_result', 'two_point_conv_result', 'two_point_attempt', 'safety', 'touchdown', 'td_team', 'return_touchdown', 'interception', 'fumble_lost',
        'sack', 'punt_blocked', 'field_goal_attempt', 'extra_point_attempt', 'total_home_score', 'total_away_score', 'sp', 'punt_attempt',
        'game_seconds_remaining', 'pass_touchdown', 'rush_touchdown', 'td_player_id', 'yards_gained', 'pass_attempt', 'rush_attempt', 'drive', 'fixed_drive', 'fixed_drive_result']


def load():
    out = []
    for y in range(2009, 2027):
        f = pathlib.Path("/home/claude/wxs_raw" if y < 2018 else "/home/claude/sa_raw") / f"pbp_{y}.parquet"
        p = pd.read_parquet(f)
        out.append(p[[c for c in COLS if c in p.columns]])
    return pd.concat(out, ignore_index=True)


def main():
    P = load()
    P = P[P.season_type.isin(["REG", "POST"])]
    for c in ['safety', 'touchdown', 'return_touchdown', 'interception', 'fumble_lost', 'sack', 'punt_blocked', 'field_goal_attempt', 'extra_point_attempt',
              'two_point_attempt', 'punt_attempt', 'sp', 'pass_touchdown', 'rush_touchdown']:
        P[c] = P[c].fillna(0)
    rows = []
    for gid, g in P.groupby("game_id", sort=False):
        g = g.sort_values("game_seconds_remaining", ascending=False, kind="stable")
        h, a = g.home_team.iloc[0], g.away_team.iloc[0]
        hs = g.total_home_score.ffill().fillna(0); as_ = g.total_away_score.ffill().fillna(0)
        q = {}
        for qq in range(1, 6):
            m = g.qtr <= qq
            q[qq] = (hs[m].max() if m.any() else 0, as_[m].max() if m.any() else 0)
        ot = int((g.qtr >= 5).any())
        # first scoring play
        sc = g[(g.sp == 1) & ((g.touchdown == 1) | (g.field_goal_result == "made") | (g.safety == 1))]
        first = None
        if len(sc):
            r = sc.iloc[0]
            first = "TD" if r.touchdown == 1 else "FG" if r.field_goal_result == "made" else "SAF"
        for side, team, opp in (("home", h, a), ("away", a, h)):
            o = g[g.posteam == team]; d = g[g.defteam == team]
            fg = o[o.field_goal_attempt == 1]; fgm = fg[fg.field_goal_result == "made"]
            xp = o[o.extra_point_attempt == 1]
            tp = o[o.two_point_attempt == 1]
            off_td = ((o.pass_touchdown == 1) | (o.rush_touchdown == 1)) & (o.td_team == team)
            # non-offensive TDs scored by team: td_team == team on plays where team is defteam (INT/fumble return) or ST returns
            nonoff = g[(g.td_team == team) & (g.touchdown == 1) & ~(((g.pass_touchdown == 1) | (g.rush_touchdown == 1)) & (g.posteam == team))]
            pts = [q[k][0] if side == "home" else q[k][1] for k in range(1, 6)]
            qp = [pts[0]] + [pts[i] - pts[i - 1] for i in range(1, 5)]
            fgd = fg.kick_distance
            kpts = (3 * ((fgm.kick_distance < 40).sum()) + 4 * ((fgm.kick_distance >= 40) & (fgm.kick_distance < 50)).sum() + 5 * (fgm.kick_distance >= 50).sum()
                    + (xp.extra_point_result == "good").sum() - (fg.field_goal_result != "made").sum() - (xp.extra_point_result != "good").sum())
            rows.append({"game_id": gid, "season": int(g.season.iloc[0]), "week": int(g.week.iloc[0]), "post": int(g.season_type.iloc[0] == "POST"),
                         "team": team, "opp": opp, "home": int(side == "home"), "pts": pts[4], "q1": qp[0], "q2": qp[1], "q3": qp[2], "q4": qp[3], "ot_pts": qp[4], "ot": ot,
                         "h1": pts[1], "h2": pts[3] - pts[1],
                         "off_td": int(off_td.sum()), "nonoff_td": int(len(nonoff)),
                         "fga": len(fg), "fgm": len(fgm), "fga40": int((fgd >= 40).sum()), "fgm40": int((fgm.kick_distance >= 40).sum()),
                         "fga50": int((fgd >= 50).sum()), "fgm50": int((fgm.kick_distance >= 50).sum()), "fg_long": float(fgm.kick_distance.max()) if len(fgm) else 0.0,
                         "fg_dist_att": float(fgd.mean()) if len(fg) else np.nan, "fg_blocked": int((fg.field_goal_result == "blocked").sum()),
                         "xpa": len(xp), "xpm": int((xp.extra_point_result == "good").sum()), "tpa": len(tp), "tpm": int((tp.two_point_conv_result == "success").sum()),
                         "k_pts": float(kpts),
                         "punts": int(o.punt_attempt.sum()), "ints": int(o.interception.sum()), "fl": int(o.fumble_lost.sum()), "sacked": int(o.sack.sum()),
                         "d_sack": int(d.sack.sum()), "d_int": int(d.interception.sum()), "d_fr": int(d.fumble_lost.sum()),
                         "d_saf": int(((d.safety == 1)).sum()), "d_blk": int(d.punt_blocked.sum() + (g[(g.posteam == opp) & (g.field_goal_result == "blocked")]).shape[0]),
                         "first_score": first, "first_by": (None if not len(sc) else (sc.iloc[0].td_team if sc.iloc[0].touchdown == 1 else sc.iloc[0].posteam))})
    T = pd.DataFrame(rows)
    # opp's non-offensive TDs (counted against this team's offense)
    o = T[["game_id", "team", "nonoff_td", "pts"]].rename(columns={"team": "opp", "nonoff_td": "opp_nonoff_td", "pts": "pa"})
    T = T.merge(o, on=["game_id", "opp"])
    T["first_score_team"] = T.first_by == T.team
    # DK D/ST points: sack1 int2 fr2 td6 saf2 blk2 + points-allowed tier (points allowed excl. opp non-offensive TDs scored vs this team's offense)
    pa = (T.pa - 7 * T.opp_nonoff_td).clip(lower=0)
    tier = np.select([pa == 0, pa <= 6, pa <= 13, pa <= 20, pa <= 27, pa <= 34], [10, 7, 4, 1, 0, -1], -4)
    T["dst_pts"] = T.d_sack + 2 * T.d_int + 2 * T.d_fr + 6 * T.nonoff_td + 2 * T.d_saf + 2 * T.d_blk + tier
    T["dst_pa_pts"] = tier
    G = pd.read_csv("/home/claude/rpdata/games.csv")
    G = G[["game_id", "home_team", "away_team", "spread_line", "total_line", "roof", "surface", "temp", "wind", "div_game", "gametime", "weekday",
           "home_moneyline", "away_moneyline", "home_score", "away_score"]]
    T.to_parquet(HERE / "tg.parquet"); G.to_parquet(HERE / "gl.parquet")
    print(len(T), T.game_id.nunique()); print(T.describe().T[["mean"]].T)


if __name__ == "__main__":
    main()
