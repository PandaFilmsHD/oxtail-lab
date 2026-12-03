import pandas as pd
import numpy as np

FIX = {'Ronald Torbert': 'Ron Torbert', 'Bradley Rogers': 'Brad Rogers', 'Bill Vinocich': 'Bill Vinovich',
       'Al Riveron': 'Alberto Riveron', 'Michael Carey': 'Mike Carey', 'Gene Stetatore': 'Gene Steratore',
       'Adrian Hall': 'Adrian Hill', 'John Perry': 'John Parry'}

METRICS = ['pen', 'pyd', 'dpi', 'ohold', 'dhold', 'rtp', 'pf', 'pre', 'hmina_pen', 'hmina_pyd', 'snaps',
           'dur_min', 'replay', 'passyd', 'rushyd', 'pts_resid', 'over', 'ats_resid', 'hcover', 'total',
           'fav_cover', 'fav_ats_resid']


def load(path):
    g = pd.read_csv(path)
    g['referee'] = g.referee.replace(FIX)
    g['pts_resid'] = g.total - g.total_line
    g['over'] = np.where(g.pts_resid > 0, 1.0, np.where(g.pts_resid < 0, 0.0, np.nan))
    g['ats_resid'] = g.result - g.spread_line          # >0 home covers
    g['hcover'] = np.where(g.ats_resid > 0, 1.0, np.where(g.ats_resid < 0, 0.0, np.nan))
    sgn = np.sign(g.spread_line)                        # +1 home fav
    g['fav_ats_resid'] = g.ats_resid * sgn
    g.loc[sgn == 0, 'fav_ats_resid'] = np.nan
    g['fav_cover'] = np.where(g.fav_ats_resid > 0, 1.0, np.where(g.fav_ats_resid < 0, 0.0, np.nan))
    g['hmina_pen'] = g.hpen - g.apen
    g['hmina_pyd'] = g.hpyd - g.apyd
    g['ghour'] = pd.to_datetime(g.gametime, format='%H:%M', errors='coerce').dt.hour
    g['tnf'] = (g.weekday == 'Thursday') & (g.game_type == 'REG')
    g['primetime'] = (g.ghour >= 19) | g.weekday.isin(['Monday', 'Thursday'])
    return g
