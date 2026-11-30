"""Defensive absences per team, for the def_over paper test (research Nov 30 2026).

importance of a defender = his average defensive snap share this season (needs 2+ games)
team index = sum of importance over DL/LB/CB/S listed Out or Doubtful on the latest injury report
Two teams' indexes summed >= 2.5 -> games went over the closing total 59% of the time (2016-24, n=157).

Injury report: ESPN (current), falling back to nflverse. Snap shares: nflverse snap_counts.
Cached in data/def_abs.json for 2 hours.
"""
import csv, datetime, io, json, re, unicodedata
from pathlib import Path
import requests

ROOT = Path(__file__).resolve().parent.parent
CACHE = ROOT / "data" / "def_abs.json"
REL = "https://github.com/nflverse/nflverse-data/releases/download"
DEF_POS = {"DE", "DT", "NT", "DL", "LB", "ILB", "OLB", "MLB", "CB", "S", "FS", "SS", "DB", "SAF", "EDGE"}
FIXT = {"WSH": "WAS", "LA": "LAR", "JAC": "JAX", "LV": "LV"}
BAD = ("out", "doubtful")


def norm(n):
    n = unicodedata.normalize("NFKD", n or "").encode("ascii", "ignore").decode().lower()
    n = re.sub(r"\b(jr|sr|ii|iii|iv|v)\b\.?", "", n)
    return re.sub(r"[^a-z]", "", n)


def tm(t):
    return FIXT.get(t, t)


def season(now):
    return now.year if now.month >= 3 else now.year - 1


def _csv(url):
    r = requests.get(url, timeout=60, headers={"User-Agent": "oxtail-lab"})
    r.raise_for_status()
    return list(csv.DictReader(io.StringIO(r.text)))


def importance(yr):
    games = {}
    for r in _csv(f"{REL}/snap_counts/snap_counts_{yr}.csv"):
        if r.get("game_type") != "REG" or (r.get("position") or "").upper() not in DEF_POS:
            continue
        try:
            pct = float(r.get("defense_pct") or 0)
        except ValueError:
            continue
        games.setdefault((norm(r["player"]), tm(r["team"])), []).append(pct)
    return {k: sum(v) / len(v) for k, v in games.items() if len(v) >= 2}


def espn_report(full):
    """[(name, pos, team, status)] from ESPN's league injury report."""
    j = requests.get("https://site.api.espn.com/apis/site/v2/sports/football/nfl/injuries", timeout=30).json()
    out = []
    for blk in j.get("injuries") or []:
        bt = full.get(blk.get("displayName")) if full else None
        for it in blk.get("injuries") or []:
            a = it.get("athlete") or {}
            pos = ((a.get("position") or {}).get("abbreviation") or "").upper()
            t = (a.get("team") or {}).get("abbreviation") or bt
            st = (it.get("status") or (it.get("type") or {}).get("description") or "").lower()
            if a.get("displayName") and t:
                out.append((a["displayName"], pos, tm(t), st))
    return out


def nflverse_report(yr, week=None):
    rows = _csv(f"{REL}/injuries/injuries_{yr}.csv")
    wk = max(int(r["week"]) for r in rows if r.get("week"))
    if week is not None and wk != int(week):
        print(f"def_absence: nflverse injuries only go to week {wk}, need {week}: skipping")
        return []
    return [(r["full_name"], (r.get("position") or "").upper(), tm(r["team"]), (r.get("report_status") or "").lower()) for r in rows if int(r["week"]) == wk]


def get(full=None, week=None, now=None):
    now = now or datetime.datetime.now(datetime.timezone.utc)
    try:
        c = json.loads(CACHE.read_text())
        if (now - datetime.datetime.fromisoformat(c["at"])).total_seconds() < 7200 and str(c.get("week")) == str(week):
            return c
    except Exception:
        pass
    yr = season(now)
    imp = importance(yr)
    src = "espn"
    try:
        rep = espn_report(full)
        if len(rep) < 50:
            raise ValueError(f"only {len(rep)} injuries")
    except Exception as e:
        print("def_absence: ESPN injuries failed, using nflverse:", e)
        rep, src = nflverse_report(yr, week), "nflverse"
    teams = {}
    for n, pos, t, st in rep:
        if not any(st.startswith(b) for b in BAD) or (pos and pos not in DEF_POS):
            continue
        v = imp.get((norm(n), t))
        if not v:
            continue
        d = teams.setdefault(t, {"idx": 0.0, "out": []})
        d["idx"] = round(d["idx"] + v, 3); d["out"].append([n, pos, round(v, 2), st])
    c = {"at": now.isoformat(), "week": week, "src": src, "teams": teams, "n_report": len(rep)}
    CACHE.write_text(json.dumps(c, separators=(",", ":")))
    print(f"def_absence: {src} report {len(rep)} rows, {len(teams)} teams with defensive starters out")
    return c


if __name__ == "__main__":
    c = get()
    print(json.dumps(sorted(((t, v["idx"]) for t, v in c["teams"].items()), key=lambda x: -x[1])[:10]))
