"""Measured game-time weather for every outdoor NFL game 2009-2026 (open-meteo archive = ERA5 reanalysis, hourly).
Window = kickoff hour + next 3 hours (4 hourly values). Writes wx_games.csv next to this script.
Needs games.csv from nflverse (schedules release) at RPDATA (default /home/claude/rpdata).
  python research/rain_props/wx_hist.py
"""
import os, sys, json, time, pathlib, datetime as dt, requests
import pandas as pd
from zoneinfo import ZoneInfo
HERE = pathlib.Path(__file__).parent
RP = pathlib.Path(os.environ.get("RPDATA", "/home/claude/rpdata"))
COORD = {"BAL00": (39.278, -76.623), "BOS00": (42.091, -71.264), "BUF00": (42.774, -78.787), "CAR00": (35.226, -80.853), "CHI98": (41.862, -87.617),
         "CIN00": (39.095, -84.516), "CLE00": (41.506, -81.700), "DEN00": (39.744, -105.020), "GNB00": (44.501, -88.062), "JAX00": (30.324, -81.637),
         "KAN00": (39.049, -94.484), "LAX97": (33.864, -118.261), "LAX99": (34.014, -118.288), "MIA00": (25.958, -80.239), "MIN98": (44.976, -93.224),
         "NAS00": (36.166, -86.771), "NYC00": (40.813, -74.074), "NYC01": (40.813, -74.074), "OAK00": (37.751, -122.200), "PHI00": (39.901, -75.168),
         "PIT00": (40.447, -80.016), "SDG00": (32.783, -117.120), "SEA00": (47.595, -122.332), "SFO00": (37.713, -122.386), "SFO01": (37.403, -121.970),
         "TAM00": (27.976, -82.503), "WAS00": (38.908, -76.864)}
VARS = "precipitation,rain,snowfall,wind_speed_10m,wind_gusts_10m,temperature_2m"


def fetch(sid):
    p = RP / f"om_{sid}.json"
    if p.exists():
        return json.loads(p.read_text())
    lat, lon = COORD[sid]
    for i in range(6):
        try:
            r = requests.get("https://archive-api.open-meteo.com/v1/archive", params={"latitude": lat, "longitude": lon, "start_date": "2009-08-01",
                             "end_date": "2026-11-30", "hourly": VARS, "wind_speed_unit": "mph", "temperature_unit": "fahrenheit", "timezone": "UTC"}, timeout=120)
            j = r.json()
            if "hourly" in j:
                p.write_text(json.dumps(j["hourly"])); return j["hourly"]
            print(sid, j); time.sleep(20 * (i + 1))
        except Exception as e:
            print(sid, e); time.sleep(10)
    return None


def main():
    g = pd.read_csv(RP / "games.csv")
    g = g[(g.season >= 2009) & (g.roof == "outdoors") & g.stadium_id.isin(COORD) & g.gametime.notna()].copy()
    out = []
    for sid, gg in g.groupby("stadium_id"):
        h = fetch(sid)
        if not h:
            continue
        idx = {t: i for i, t in enumerate(h["time"])}
        for _, r in gg.iterrows():
            k = dt.datetime.fromisoformat(f"{r.gameday} {r.gametime}").replace(tzinfo=ZoneInfo("America/New_York")).astimezone(dt.timezone.utc)
            i = idx.get(k.strftime("%Y-%m-%dT%H:00"))
            if i is None:
                continue
            w = lambda v: [x for x in h[v][i:i + 4] if x is not None]
            pr, sn, wd, gu, tp = w("precipitation"), w("snowfall"), w("wind_speed_10m"), w("wind_gusts_10m"), w("temperature_2m")
            if not wd:
                continue
            out.append({"game_id": r.game_id, "season": r.season, "week": r.week, "home": r.home_team, "away": r.away_team, "kick_utc": k.isoformat(),
                        "precip_mm": round(sum(pr), 2), "precip_max": max(pr), "snow_cm": round(sum(sn), 2), "wind": round(sum(wd) / len(wd), 1),
                        "gust": max(gu), "temp": round(sum(tp) / len(tp), 1), "sched_wind": r.wind, "sched_temp": r.temp,
                        "total_line": r.total_line, "spread_line": r.spread_line, "total": r.total})
    d = pd.DataFrame(out)
    d.to_csv(HERE / "wx_games.csv", index=False)
    print(len(d), "games")


if __name__ == "__main__":
    main()
