"""Build per-game officiating features from nflverse pbp + games.csv.
Usage: python3 -I build.py OUT_CSV GAMES_CSV PBP_FILE [PBP_FILE ...]
"""
import sys
import pandas as pd
import numpy as np

out, games_csv, files = sys.argv[1], sys.argv[2], sys.argv[3:]
COLS = ['game_id', 'home_team', 'away_team', 'play_type', 'penalty', 'penalty_type', 'penalty_yards',
        'penalty_team', 'time_of_day', 'replay_or_challenge', 'passing_yards', 'rushing_yards',
        'pass_attempt', 'rush_attempt', 'sack', 'touchdown', 'season_type', 'aborted_play']
rows = []
for f in files:
    d = pd.read_parquet(f, columns=[c for c in COLS])
    d['pen'] = d.penalty.fillna(0) == 1
    pt = d.penalty_type.fillna('')
    d['dpi'] = d.pen & (pt == 'Defensive Pass Interference')
    d['ohold'] = d.pen & (pt == 'Offensive Holding')
    d['dhold'] = d.pen & (pt.isin(['Defensive Holding', 'Illegal Contact']))
    d['rtp'] = d.pen & (pt == 'Roughing the Passer')
    d['pf'] = d.pen & pt.isin(['Unnecessary Roughness', 'Personal Foul', 'Face Mask', 'Roughing the Passer',
                                'Unsportsmanlike Conduct', 'Horse Collar Tackle', 'Taunting'])
    d['pre'] = d.pen & pt.isin(['False Start', 'Defensive Offside', 'Neutral Zone Infraction', 'Encroachment',
                                 'Delay of Game', 'Illegal Formation', 'Illegal Shift', 'Illegal Motion'])
    d['hpen'] = d.pen & (d.penalty_team == d.home_team)
    d['apen'] = d.pen & (d.penalty_team == d.away_team)
    d['pyd'] = np.where(d.pen, d.penalty_yards.fillna(0), 0)
    d['hpyd'] = np.where(d.hpen, d.penalty_yards.fillna(0), 0)
    d['apyd'] = np.where(d.apen, d.penalty_yards.fillna(0), 0)
    d['snap'] = d.play_type.isin(['pass', 'run', 'qb_kneel', 'qb_spike', 'no_play'])
    d['scrim'] = d.play_type.isin(['pass', 'run'])
    d['t'] = pd.to_datetime(d.time_of_day, errors='coerce', utc=True)
    g = d.groupby('game_id').agg(
        pen=('pen', 'sum'), pyd=('pyd', 'sum'), dpi=('dpi', 'sum'), ohold=('ohold', 'sum'),
        dhold=('dhold', 'sum'), rtp=('rtp', 'sum'), pf=('pf', 'sum'), pre=('pre', 'sum'),
        hpen=('hpen', 'sum'), apen=('apen', 'sum'), hpyd=('hpyd', 'sum'), apyd=('apyd', 'sum'),
        snaps=('snap', 'sum'), scrim=('scrim', 'sum'), replay=('replay_or_challenge', 'sum'),
        passyd=('passing_yards', 'sum'), rushyd=('rushing_yards', 'sum'),
        passatt=('pass_attempt', 'sum'), rushatt=('rush_attempt', 'sum'),
        tmin=('t', 'min'), tmax=('t', 'max'))
    g['dur_min'] = (g.tmax - g.tmin).dt.total_seconds() / 60
    g.loc[(g.dur_min < 120) | (g.dur_min > 300), 'dur_min'] = np.nan
    rows.append(g.drop(columns=['tmin', 'tmax']).reset_index())
    print(f, len(g), file=sys.stderr)
feat = pd.concat(rows)
gm = pd.read_csv(games_csv)
m = gm.merge(feat, on='game_id', how='left')
m.to_csv(out, index=False)
print(m.shape, m.pen.notna().sum())
