"""Pre-game FORECASTS for outdoor games 2025-26 (open-meteo previous-runs API: what the forecast said 1 and 2 days before).
For each game: kickoff hour + 3h window -> forecast precip mm (sum), max precip probability, mean wind mph, snowfall, temp. Writes fc_games.json.
  python research/rain_props/fc_hist.py
"""
import json, time, pathlib, datetime as dt, requests
import pandas as pd
from concurrent.futures import ThreadPoolExecutor
HERE = pathlib.Path(__file__).parent
OUT = HERE / "fc_games.json"
import sys; sys.path.insert(0, str(HERE)); from wx_hist import COORD
G = pd.read_csv(HERE / "wx_games.csv"); G = G[G.season >= 2025]
SCHED = pd.read_csv("/home/claude/rpdata/games.csv").set_index("game_id")
FC = json.loads(OUT.read_text()) if OUT.exists() else {}
V = ["precipitation", "precipitation_probability", "wind_speed_10m", "snowfall", "temperature_2m"]


def one(r):
    if r.game_id in FC and FC[r.game_id]:
        return
    lat, lon = COORD[SCHED.loc[r.game_id, "stadium_id"]]
    k = dt.datetime.fromisoformat(r.kick_utc)
    hv = [f"{v}_previous_day{d}" for v in V for d in (1, 2)]
    for i in range(5):
        try:
            j = requests.get("https://previous-runs-api.open-meteo.com/v1/forecast", params={"latitude": lat, "longitude": lon, "hourly": ",".join(hv),
                             "wind_speed_unit": "mph", "temperature_unit": "fahrenheit", "timezone": "UTC", "start_date": k.date().isoformat(),
                             "end_date": (k + dt.timedelta(hours=4)).date().isoformat()}, timeout=40).json()
            h = j["hourly"]; s = h["time"].index(k.strftime("%Y-%m-%dT%H:00"))
            out = {}
            for d in (1, 2):
                g = lambda v: [x for x in h[f"{v}_previous_day{d}"][s:s + 4] if x is not None]
                pr, pp, wd, sn, tp = g("precipitation"), g("precipitation_probability"), g("wind_speed_10m"), g("snowfall"), g("temperature_2m")
                out[d] = None if not wd else {"precip": round(sum(pr), 2), "pp": max(pp) if pp else None, "wind": round(sum(wd) / len(wd), 1),
                                              "snow": round(sum(sn), 2), "temp": round(sum(tp) / len(tp), 1)}
            FC[r.game_id] = out; return
        except Exception as e:
            time.sleep(5 * (i + 1))
    FC[r.game_id] = None


with ThreadPoolExecutor(4) as ex:
    list(ex.map(one, [r for _, r in G.iterrows()]))
OUT.write_text(json.dumps(FC))
print(len(FC), "games;", sum(v is None for v in FC.values()), "missing")
