"""Turn data/model.json into everything the site shows (docs/data/latest.json + docs/data/history.json).

What it does:
  1. Values every player week by week (season avg + recent form, opponent matchup, injury odds).
  2. Sims the rest of the regular season and the playoff bracket (vectorized Monte Carlo).
  3. Searches 1-for-1, 2-for-1 and 1-for-2 trades with every team and sims the best ones.
  4. Ranks waiver adds, builds ROS + playoff rankings, finds bubble teams, writes a plain-English take.
"""
import json, math, os, sys, time, pathlib, itertools
import numpy as np

ROOT = pathlib.Path(__file__).resolve().parent.parent
CFG = json.loads((ROOT / "config.json").read_text())
A = json.loads((ROOT / "assumptions.json").read_text())
LID = os.environ.get("LEAGUE") or str(CFG.get("default_league"))
LDIR = ROOT / "data" / LID
M = json.loads((LDIR / "model.json").read_text())
PREV_P = LDIR / "model_prev.json"
OUT = ROOT / "docs" / "data" / LID
OUT.mkdir(parents=True, exist_ok=True)
LCFG = (CFG.get("leagues") or {}).get(LID, {})
LA = (A.get("leagues") or {}).get(LID, {})   # per-league assumptions (core players, teams you won't trade with)

ME = M.get("my_team") or LCFG.get("team_id")
CUR, REG = M["cur"], M["reg_end"]
PO1, PO2, PO3 = REG + 1, REG + 2, REG + 3
WKS = [w for w in range(CUR, PO3 + 1)]
WGT = A["weights"]
SD = WGT["weekly_sd"]
POSID = {"QB": "1", "RB": "2", "WR": "3", "TE": "4", "K": "5", "D": "16"}
SKILL = ("QB", "RB", "WR", "TE")
# ---------------- league settings: straight from ESPN, then any overrides in config.json ----------------
DEFAULT_SETTINGS = {"teams": len(M["teams"]), "ppr": 1, "pass_td": 4, "playoff_teams": M["po_teams"], "reg_end": M["reg_end"],
                    "slots": {"QB": 1, "RB": 2, "WR": 2, "TE": 1, "FLEX": 1, "D": 1, "K": 1},
                    "scoring": {"3": 0.04, "4": 4, "20": -2, "24": 0.1, "25": 6, "53": 1, "42": 0.1, "43": 6, "72": -2, "19": 2, "26": 2, "44": 2}}
SET = {**DEFAULT_SETTINGS, **(M.get("settings") or {})}
SET["source"] = "ESPN" if M.get("settings") else "defaults (no ESPN settings in this pull)"
OVR_SET = {k: v for k, v in {**(CFG.get("league_overrides") or {}), **(LCFG.get("overrides") or {})}.items() if not k.startswith("_")}
SET.update(OVR_SET)
SC = {**DEFAULT_SETTINGS["scoring"], **(SET.get("scoring") or {})}
if "ppr" in OVR_SET: SC["53"] = OVR_SET["ppr"]
if "pass_td" in OVR_SET: SC["4"] = OVR_SET["pass_td"]
SET["ppr"], SET["pass_td"] = SC.get("53", 0), SC.get("4", 4)
FOUR = SET.get("playoff_teams") == 4
R1, SEMI, FINAL = (None, PO1, PO2) if FOUR else (PO1, PO2, PO3)   # 4-team playoffs: semis then final, no bye round
PLW = [w for w in (R1, SEMI, FINAL) if w]
ELIG = {"QB": ("QB",), "RB": ("RB",), "WR": ("WR",), "TE": ("TE",), "D": ("D",), "K": ("K",), "FLEX": ("RB", "WR", "TE"),
        "RB/WR": ("RB", "WR"), "WR/TE": ("WR", "TE"), "OP": ("QB", "RB", "WR", "TE")}
ORDER = ["QB", "RB", "WR", "TE", "D", "K", "RB/WR", "WR/TE", "FLEX", "OP"]
SLOTS = [(s, int(SET["slots"][s])) for s in ORDER if SET["slots"].get(s)]


def league_pts(x):
    """Score an nflverse box-score line with this league's ESPN scoring."""
    return (x.get("passyd", 0) * SC.get("3", 0) + x.get("ptd", 0) * SC.get("4", 0) + x.get("int_", 0) * SC.get("20", 0) +
            x.get("rushyd", 0) * SC.get("24", 0) + x.get("rutd", 0) * SC.get("25", 0) + x.get("rec", 0) * SC.get("53", 0) +
            x.get("recyd", 0) * SC.get("42", 0) + x.get("retd", 0) * SC.get("43", 0) + x.get("fl", 0) * SC.get("72", 0) + x.get("two", 0) * SC.get("19", 2))


def league_xpts(xs):
    """Score an expected stat line (ffopportunity) with this league's scoring."""
    return (xs["pass_yards_gained_exp"] * SC.get("3", 0) + xs["pass_touchdown_exp"] * SC.get("4", 0) + xs["pass_interception_exp"] * SC.get("20", 0) +
            xs["rush_yards_gained_exp"] * SC.get("24", 0) + xs["rush_touchdown_exp"] * SC.get("25", 0) + xs["receptions_exp"] * SC.get("53", 0) +
            xs["rec_yards_gained_exp"] * SC.get("42", 0) + xs["rec_touchdown_exp"] * SC.get("43", 0) +
            (xs["pass_two_point_conv_exp"] + xs["rush_two_point_conv_exp"] + xs["rec_two_point_conv_exp"]) * SC.get("19", 2))
rng = np.random.default_rng(12345)   # fixed seed: same inputs give the same odds
AVAIL = {k: v for k, v in A["avail"].items() if not k.startswith("_")}
OVR = {k: v for k, v in A["override"].items() if not k.startswith("_")}
CORE = set(LA.get("core", []))
NO_TRADE = set(LA.get("no_trade_teams", []))

# ---------------- rosters ----------------
P = {}
for p in M["players"]:
    P.setdefault(p["n"], p)
TEAMS = {t["id"]: t for t in M["teams"]}
TNAME = {t["id"]: t["name"] for t in M["teams"]}
ROSTER = {t["id"]: [] for t in M["teams"]}
for p in P.values():
    if p["t"] in ROSTER:
        ROSTER[p["t"]].append(p["n"])


# ---------------- player values ----------------
def opp(p, w):
    return (M["games"].get(p["nfl"]) or {}).get(str(w))  # None = bye


def opp_rank(p, w):
    g = opp(p, w)
    if not g:
        return None
    if g == "?":
        return 16
    return (M["rank"].get(POSID[p["pos"]]) or {}).get(g.lstrip("@"), 16)


def recent(p):
    ws = sorted((int(w) for w in p["wk"] if CUR - 5 <= int(w) < CUR), reverse=True)
    v = [p["wk"][str(w)] for w in ws if p["wk"][str(w)] > 0][:4]
    return sum(v) / len(v) if len(v) >= 2 else None


# ---------------- usage + profile (nflverse + ESPN extras) ----------------
import re, statistics
UP = ROOT / "data" / "usage.json"
_U = json.loads(UP.read_text()) if UP.exists() else {}
USAGE, NFLTEAMS = _U.get("players", {}), _U.get("teams", {})


def norm(n):
    n = n.lower().replace(".", "").replace("'", "").replace("’", "")
    n = re.sub(r"\b(jr|sr|ii|iii|iv|v)\b", "", n)
    return re.sub(r"[^a-z]", "", n)


def games_left(p, through=18):
    return sum(1 for w in range(CUR, through + 1) if opp(p, w))


def sched_grade(p, weeks):
    rk = [opp_rank(p, w) for w in weeks if opp(p, w)]
    if not rk:
        return None, None
    a = sum(rk) / len(rk)
    return round(a, 1), ("Easy" if a >= 21 else "Tough" if a <= 12 else "Average")


def mean(xs):
    xs = [x for x in xs if x is not None]
    return round(sum(xs) / len(xs), 1) if xs else None


# ---------------- schedule-adjusted fantasy points allowed (the 4for4 / FantasyPros SOS idea) ----------------
# For every defense: how many more (or fewer) points did each position score against them than those same players normally score?
TEAMFIX = {"LA": "LAR", "WAS": "WSH", "JAC": "JAX", "LVR": "LV", "OAK": "LV", "SD": "LAC", "STL": "LAR"}
AFPA, AFPA_N, POS_GROUP_AVG, AFPA_RANK = {}, {}, {}, {}
_acc, _games, _grp = {}, {}, {}
for e in USAGE.values():
    pos_ = e.get("pos")
    if pos_ not in SKILL:
        continue
    wks = [x for x in e.get("weeks", []) if x["w"] < CUR]
    if len(wks) < 4:
        continue
    pts_ = [league_pts(x) for x in wks]
    avg_ = sum(pts_) / len(pts_)
    for x, pt in zip(wks, pts_):
        d = TEAMFIX.get(x.get("opp"), x.get("opp"))
        if not d:
            continue
        k = (d, pos_)
        _acc[k] = _acc.get(k, 0) + (pt - avg_)
        _games.setdefault(k, set()).add(x["w"])
        _grp[(d, pos_, x["w"])] = _grp.get((d, pos_, x["w"]), 0) + pt
for pos_ in SKILL:
    vals = [v for (d, ps, w), v in _grp.items() if ps == pos_]
    POS_GROUP_AVG[pos_] = sum(vals) / len(vals) if vals else 1
for (d, pos_), tot in _acc.items():
    n_ = len(_games[(d, pos_)])
    AFPA[(d, pos_)] = tot / n_          # extra points per game this defense gives the position, vs those players' norms
    AFPA_N[(d, pos_)] = n_
for pos_ in SKILL:
    L = sorted([d for (d, ps) in AFPA if ps == pos_], key=lambda d: AFPA[(d, pos_)])
    for i, d in enumerate(L):
        AFPA_RANK[(d, pos_)] = i + 1    # 1 = toughest, 32 = easiest (same direction as before)
print(f"schedule-adjusted points allowed: {len(AFPA)} defense/position pairs")


_AFPA_CACHE = {}
def afpa_upto(W):
    """Same schedule-adjusted points allowed, but only from games before week W (no peeking)."""
    if W in _AFPA_CACHE:
        return _AFPA_CACHE[W]
    acc, games, grp = {}, {}, {}
    for e in USAGE.values():
        pos_ = e.get("pos")
        if pos_ not in SKILL:
            continue
        wks = [x for x in e.get("weeks", []) if x["w"] < W]
        if len(wks) < 3:
            continue
        pts_ = [league_pts(x) for x in wks]; avg_ = sum(pts_) / len(pts_)
        for x, pt in zip(wks, pts_):
            d = TEAMFIX.get(x.get("opp"), x.get("opp"))
            if not d:
                continue
            acc[(d, pos_)] = acc.get((d, pos_), 0) + (pt - avg_)
            games.setdefault((d, pos_), set()).add(x["w"])
            grp[(d, pos_, x["w"])] = grp.get((d, pos_, x["w"]), 0) + pt
    gavg = {}
    for pos_ in SKILL:
        vals = [v for (d, ps, w), v in grp.items() if ps == pos_]
        gavg[pos_] = sum(vals) / len(vals) if vals else 1
    out = {}
    for k, tot in acc.items():
        n_ = len(games[k]); out[k] = (n_ / (n_ + 4)) * (tot / n_) / max(1.0, gavg[k[1]])   # shrunk excess as a fraction
    _AFPA_CACHE[W] = out
    return out
MATCH_S, MATCH_CAP = 1.0, 0.20   # strength + cap of the matchup effect; the backtest below tunes them

def opp_factor(p, w):
    """Matchup multiplier for player p in week w."""
    g = opp(p, w)
    if not g or g == "?":
        return 1.0
    d = g.lstrip("@")
    k = (d, p["pos"])
    if k in AFPA:
        shrink = AFPA_N[k] / (AFPA_N[k] + 4)            # small samples get pulled toward average
        cap = min(MATCH_CAP, 0.15 if p["pos"] in ("QB", "RB") else 0.08)   # research: defenses barely move WR/TE
        return max(1 - cap, min(1 + cap, 1 + MATCH_S * shrink * AFPA[k] / max(1.0, POS_GROUP_AVG[p["pos"]])))
    rk = opp_rank(p, w)
    return 1 + ((rk or 16.5) - 16.5) / 16.5 * WGT["matchup_swing"]


_espn_rank = opp_rank
def opp_rank(p, w):
    g = opp(p, w)
    if g and g != "?" and (g.lstrip("@"), p["pos"]) in AFPA_RANK:
        return AFPA_RANK[(g.lstrip("@"), p["pos"])]
    return _espn_rank(p, w)


PROF = {}
for n, p in P.items():
    if p["pos"] not in SKILL:
        continue
    pts = [p["wk"][k] for k in sorted(p["wk"], key=int) if int(k) < CUR]
    played = [x for x in pts if x != 0]
    e = USAGE.get(norm(n), {})
    u = [x for x in e.get("weeks", []) if x["w"] < CUR]
    pr = {"nfl": p["nfl"], "own": p["own"], "own_chg": p.get("own_chg"), "start_pct": p.get("start_pct"), "outlook": p.get("outlook") or None,
          "status": p.get("inj"), "ngs": e.get("ngs"), "pfr": e.get("pfr"), "report": e.get("injury") if (e.get("injury") or {}).get("week", 0) >= CUR - 1 else None, "depth": e.get("depth"),
          "team_ctx": NFLTEAMS.get(e.get("team") or "", None)}
    if len(played) >= 3:
        s = sorted(played)
        q = lambda f: s[min(len(s) - 1, int(f * (len(s) - 1) + 0.5))]
        hi_, lo_ = (25, 15) if p["pos"] == "QB" else (20, 8)
        pr.update(floor=round(q(0.25), 1), ceiling=round(q(0.75), 1), sd=round(statistics.pstdev(played), 1),
                  boom=round(100 * sum(x >= hi_ for x in played) / len(played)), bust=round(100 * sum(x < lo_ for x in played) / len(played)), games=len(played))
    if len(u) >= 3:
        last = u[-3:]
        g = lambda rows, k: mean([x.get(k) for x in rows])
        opps = [x.get("tgt", 0) + x.get("car", 0) for x in u]
        so, lo = sum(opps) / len(opps), sum(opps[-3:]) / 3
        pr.update(tsh=g(u, "tsh"), tsh3=g(last, "tsh"), ash=g(u, "ash"), csh=g(u, "csh"), csh3=g(last, "csh"), wopr=g(u, "wopr"), wopr3=g(last, "wopr"),
                  opp_g=round(so, 1), opp_g3=round(lo, 1), snap=g(u, "snap"), snap3=g(last, "snap"), epa=round(sum(x.get("epa", 0) for x in u), 1),
                  rz_tgt=sum(x.get("rz_tgt", 0) for x in u), rz_car=sum(x.get("rz_car", 0) for x in u), gl_car=sum(x.get("gl_car", 0) for x in u),
                  i10_tgt=sum(x.get("i10_tgt", 0) for x in u), trend=round(lo / so, 2) if so > 0 and p["pos"] != "QB" else None)
        xs = [x for x in u if x.get("xs")]
        if xs:  # expected points from usage, rescored with this league's settings (PPR, pass TD value, etc.)
            xl = [league_xpts(x["xs"]) for x in xs]
            al = [league_pts(x) for x in xs]
            xpg = sum(xl) / len(xl)
            pr.update(xfp=round(xpg, 1), xfp4=round(sum(xl[-4:]) / len(xl[-4:]), 1), fpoe=round(sum(al) / len(al) - xpg, 1))
            # split usage value into TD and non-TD parts: yards/catch efficiency is sticky, TD luck isn't
            def _xtd(xx):
                return (xx["pass_touchdown_exp"] * SC.get("4", 0) + xx["rush_touchdown_exp"] * SC.get("25", 0) + xx["rec_touchdown_exp"] * SC.get("43", 0))
            def _atd(x):
                return x.get("ptd", 0) * SC.get("4", 0) + x.get("rutd", 0) * SC.get("25", 0) + x.get("retd", 0) * SC.get("43", 0)
            xtd = [_xtd(x["xs"]) for x in xs]; atd = [_atd(x) for x in xs]
            nx = [a - b for a, b in zip(xl, xtd)]; na = [a - b for a, b in zip(al, atd)]
            pr.update(xfp_ntd=round(sum(nx) / len(nx), 2), xfp_td=round(sum(xtd) / len(xtd), 2),
                      xfp_ntd4=round(sum(nx[-4:]) / len(nx[-4:]), 2), xfp_td4=round(sum(xtd[-4:]) / len(xtd[-4:]), 2),
                      eff_ntd=round(sum(na) / max(0.1, sum(nx)), 3), games_x=len(xs))
            for x, xv in zip(xs, xl):
                x["xfp"] = round(xv, 1)
    gl = games_left(p, 17)
    if p.get("espn_ros") and gl:
        pg_ = p["espn_ros"] / gl
        if p["avg"] <= 0 or 0.35 * p["avg"] <= pg_ <= 2.5 * p["avg"]:   # ignore projections that don't make sense
            pr["espn_ros_pg"] = round(pg_, 1)
    pr["sos_ros"], pr["sos_ros_label"] = sched_grade(p, [w for w in WKS if CUR < w <= REG])
    pr["sos_po"], pr["sos_po_label"] = sched_grade(p, [SEMI, FINAL])
    pr["schedule"] = [{"w": w, "opp": opp(p, w) or "BYE", "rank": opp_rank(p, w)} for w in WKS]
    for x in u:
        x["pts"] = round(league_pts(x), 1)
    pr["log"] = [{k: x.get(k) for k in ("w", "opp", "pts", "xfp", "tgt", "rec", "recyd", "car", "rushyd", "td", "tsh", "csh", "snap", "att", "passyd", "rz_tgt", "rz_car")} for x in u]
    PROF[n] = pr


_KR = _U.get("kick") or {}
KICK = {int(w): {TEAMFIX.get(t, t): v for t, v in d.items()} for w, d in _KR.items()}
SEASON = int(M.get("season") or 2026)
# ---------------- automatic availability: who plays which week, from ESPN status + practice reports + ESPN news ----------------
import re as _re
SEASON_END = _re.compile(r"(remainder of the (?:20\d\d )?season|season-ending|(?:out|sidelined|done|miss|lost) for (?:the )?(?:rest of the |remainder of the )?(?:20\d\d )?(?:regular )?season|rest of (?:the )?(?:20\d\d )?(?:regular )?season|remainder of the (?:20\d\d )?regular season|won't return this season|will not return this season|season is over|torn (?:his )?acl|tearing his acl|ruptured (?:his )?achilles|torn achilles)", _re.I)
RET_WK = _re.compile(r"(?:return|back|activated|debut)\D{0,40}?week (\d{1,2})|week (\d{1,2})\D{0,25}?(?:return|comeback)", _re.I)
LONG = _re.compile(r"(several weeks|multiple weeks|extended (?:period|absence)|four to six weeks|4-6 weeks|six to eight weeks|long-term|underwent (?:\w+ )?surgery|(?:will|to) miss (?:some )?time|fractured|broken (?:ankle|leg|fibula|foot))", _re.I)
DATE_RE = _re.compile(r"(?:return|back|activated|eligible|chance for game action|next chance)[^.]{0,60}?\b(Jan|Feb|Mar|Sept?|Oct|Nov|Dec)[a-z]*\.?\s+(\d{1,2})\b", _re.I)
SHORT = _re.compile(r"(day-to-day|week-to-week|considered questionable|optimistic|expected to play|should be fine)", _re.I)
def auto_avail(n):
    p = P[n]; inj = p.get("inj") or "ACTIVE"
    if inj == "ACTIVE":
        return None
    nw = p.get("news") or {}
    txt = ((nw.get("text") or "") + " " + (nw.get("type") or "") + " " + (nw.get("fstatus") or "") + " " + (p.get("outlook") or "")).strip()   # freshest news first
    rep = ((USAGE.get(norm(n)) or {}).get("injury") or {})
    prac = (rep.get("practice") or "") if (rep.get("week") or 0) >= CUR else ""   # only this week's practice reports count
    played = [int(w) for w, v in p["wk"].items() if v and int(w) < CUR]
    last = max(played) if played else CUR - 1
    q, why = {}, ""
    last_ = [w for w in n.split() if w.rstrip(".") not in ("Jr", "Sr", "II", "III", "IV")][-1].lower()
    se = SEASON_END.search(txt)
    near = se and any(last_ in txt.lower()[max(0, i - 220): i + 40] or "he " in txt.lower()[max(0, i - 120): i] for i in [se.start()])
    if se and near and inj in ("OUT", "INJURY_RESERVE"):
        return {str(w): 0.0 for w in WKS}, "Out for the season (ESPN news)."
    m_ = RET_WK.search(txt); ret = None
    if m_:
        ret = int(m_.group(1) or m_.group(2))
        if ret < CUR:
            ret = None   # old news about a week that already passed
    md = DATE_RE.search(txt)   # "earliest return date is Sunday, Dec. 20" -> the NFL week of that date
    if md and KICK:
        try:
            import datetime as _d
            mo = ["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"].index(md.group(1)[:3].lower()) + 1
            yr = SEASON if mo >= 8 else SEASON + 1
            dt = _d.datetime(yr, mo, int(md.group(2)), 23, tzinfo=_d.timezone.utc)
            wk_ = min((w for w, d in KICK.items() if d and max(d.values()) >= dt.strftime("%Y-%m-%dT")), default=None)
            if wk_ and wk_ >= CUR:
                ret = max(ret or 0, wk_)
        except Exception:
            pass
    if nw.get("ret"):   # ESPN's own expected return date -> NFL week
        try:
            import datetime as _d
            rd = _d.datetime.fromisoformat(nw["ret"].replace("Z", "+00:00")[:25])
            days = (rd - _d.datetime.now(_d.timezone.utc)).total_seconds() / 86400
            rw = CUR + max(0, int(-(-(days - 3) // 7)))   # games are Thu-Mon, so round up past the weekend
            if rw > PO3 + 1:
                return {str(w): 0.0 for w in WKS}, f"ESPN's expected return is after the fantasy season ({nw['ret'][:10]})."
            ret = max(ret or 0, rw)
        except Exception:
            pass
    if inj == "INJURY_RESERVE":
        start = max(CUR, last + 5)   # NFL IR: at least 4 games missed
        if ret: start = max(start, ret)
        if "Limited" in prac or "Full" in prac: start = max(CUR, start - 1)   # practicing = return window opened
        ramp = [0.4, 0.65, 0.8, 0.85]
        if CUR - last >= 6 and not ("Limited" in prac or "Full" in prac) and not ret:
            ramp = [0.25, 0.45, 0.6, 0.65]   # out 6+ weeks with no practice or return news: plenty never come back this season
        if _re.search(r"minimum (?:number|amount)|only the minimum|expected to return|on track to return|designated (?:him |\w+ )?(?:for|to) return", txt, _re.I):
            ramp = [0.65, 0.8, 0.85, 0.88]   # news says he should be back as soon as he's eligible
        for w in WKS:
            q[str(w)] = 0.0 if w < start else ramp[min(w - start, 3)]
        why = f"On IR (last played Wk {last}). Earliest realistic return Wk {start}" + (" per ESPN news" if ret else "") + (", and he's back at practice" if ("Limited" in prac or "Full" in prac) else "") + "."
    elif inj in ("OUT", "SUSPENSION"):
        lg = LONG.search(txt)
        steps = [0.0, 0.2, 0.5, 0.75, 0.85] if lg else [0.0, 0.6, 0.8, 0.9]
        if ret: steps = [0.0] * max(0, ret - CUR) + [0.7, 0.85, 0.9]
        for i, w in enumerate(WKS):
            q[str(w)] = steps[min(i, len(steps) - 1)]
        why = "Ruled out this week" + (", news says it's a multi-week injury" if lg else "") + (f", ESPN says return around Wk {ret}" if ret else "") + "."
    elif inj == "DOUBTFUL":
        lg = LONG.search(txt)
        steps = [0.0, 0.15, 0.35, 0.55, 0.7] if lg else [0.03, 0.7, 0.9]
        for i, w in enumerate(WKS):
            q[str(w)] = steps[min(i, len(steps) - 1)]   # 2022-25: regular starters listed Doubtful played 1% of the time
        why = "Doubtful this week" + (", and the news says he'll miss real time." if lg else " (starters listed Doubtful almost never play).")
    else:   # QUESTIONABLE
        # 2022-25 injury reports, regular starters listed Questionable: played 87% after a full practice, 69% limited, 56% no practice, 70% overall
        c0 = 0.87 if "Full" in prac else 0.56 if "Did Not" in prac else 0.69 if "Limited" in prac else 0.70
        if SHORT.search(txt): c0 = max(c0, 0.85)
        for i, w in enumerate(WKS):
            q[str(w)] = c0 if i == 0 else 0.95
        why = "Questionable this week" + (f" ({prac.replace(' in Practice', '').replace(' In Practice', '').lower()})" if prac else "") + "."
    return q, why
AUTO, AUTO_WHY = {}, {}
for n in P:
    r_ = auto_avail(n)
    if r_:
        AUTO[n], AUTO_WHY[n] = r_
MANUAL = {k: v for k, v in AVAIL.items() if isinstance(v, dict) and v.get("manual")}
AVAIL = {**AUTO, **MANUAL}   # your own "manual": true entries in assumptions.json still win
print(f"auto availability: {len(AUTO)} injured players, {len(MANUAL)} manual overrides; Puka: {AUTO.get('Puka Nacua')}")

# ---------------- fill-in check: did he only score because the starter in front of him was hurt? ----------------
HURT = ("OUT", "INJURY_RESERVE", "SUSPENSION", "DOUBTFUL")
def team_weeks(nfl):
    ws = set()
    for e in USAGE.values():
        if e.get("team") == nfl:
            ws.update(x["w"] for x in e.get("weeks", []))
    return ws
FILLIN = {}
for n, p in P.items():
    if p["pos"] not in ("RB", "WR", "TE"):
        continue
    e = USAGE.get(norm(n)) or {}
    u = [x for x in e.get("weeks", []) if x.get("pts") is not None]
    if len(u) < 2 or ((e.get("depth") or {}).get("rank") == 1) or p.get("own", 0) >= 70:
        continue   # starters and guys the whole league rosters aren't fill-ins
    for m, q_ in P.items():
        if m == n or q_["nfl"] != p["nfl"] or q_["pos"] != p["pos"] or q_.get("inj") in HURT:
            continue
        em = USAGE.get(norm(m)) or {}
        if q_["avg"] < 0.8 * p["avg"] or ((em.get("depth") or {}).get("rank") != 1 and not (q_["avg"] > p["avg"] and q_.get("own", 0) >= 60)):
            continue   # the guy in front of him has to actually be the better player
        played = {x["w"] for x in em.get("weeks", []) if (x.get("snap") or 0) >= 25}
        out_w = {x["w"] for x in u if x["w"] not in played}
        pts_out = sum(league_pts(x) for x in u if x["w"] in out_w)
        tot = sum(league_pts(x) for x in u)
        if tot <= 0 or pts_out / tot < 0.6:
            continue
        with_ = [league_pts(x) for x in u if x["w"] in played]
        FILLIN[n] = {"starter": m, "out_weeks": sorted(out_w), "with_pg": (sum(with_) / len(with_)) if len(with_) >= 2 else None, "n_with": len(with_)}
        break
print(f"fill-in guys (scored mostly while the starter was out): {len(FILLIN)}", ", ".join(f"{k} (behind {v['starter']})" for k, v in FILLIN.items()))

# ---------------- role changes: judge a guy on games since his job changed, not the whole season ----------------
ROLE = {}
for n, p in P.items():
    if p["pos"] not in ("RB", "WR", "TE", "QB"):
        continue
    u = [x for x in (USAGE.get(norm(n)) or {}).get("weeks", []) if x["w"] < CUR and x.get("snap") is not None]
    if len(u) < 4:
        continue
    best = None
    for k in range(1, len(u) - 2):   # at least 3 games in the new role
        a, b = [x["snap"] for x in u[:k]], [x["snap"] for x in u[k:]]
        d = sum(b) / len(b) - sum(a) / len(a)
        if abs(d) >= 20 and (best is None or abs(d) > abs(best[1])):
            best = (k, d)
    if not best:
        continue
    k, d = best
    since = u[k]["w"]
    pts = [v for w_, v in p["wk"].items() if int(w_) >= since and int(w_) < CUR and v]
    if len(pts) < 3:
        continue
    xs_ = [league_xpts(x["xs"]) for x in u[k:] if x.get("xs")]
    pavg = sum(pts) / len(pts)
    ravg = 0.5 * pavg + 0.5 * (sum(xs_) / len(xs_)) if len(xs_) >= 2 else pavg   # half what he scored, half what his usage was worth: one TD-fest can't carry it
    ROLE[n] = {"since": since, "avg": round(ravg, 1), "pts_avg": round(pavg, 1), "xfp_avg": round(sum(xs_) / len(xs_), 1) if xs_ else None, "games": len(pts), "dir": "up" if d > 0 else "down",
               "snap_before": round(sum(x["snap"] for x in u[:k]) / k), "snap_after": round(sum(x["snap"] for x in u[k:]) / (len(u) - k))}
AVG = {n: (ROLE[n]["avg"] if n in ROLE and n not in FILLIN else p["avg"]) for n, p in P.items()}   # "his average" = average in his current role
print(f"role changes: {len(ROLE)} (e.g. " + ", ".join(f"{k} since Wk{v['since']} {v['avg']} vs {P[k]['avg']}" for k, v in list(ROLE.items())[:5]) + ")")

# ---------------- backtest: which mix of season avg / last 4 / usage actually predicted past weeks best? ----------------
# Vegas: each team's implied points for a week (spread + over/under), keyed by ESPN team code
_RAWL = _U.get("lines") or {}
LINES = {int(w): {TEAMFIX.get(t, t): v for t, v in d.items()} for w, d in _RAWL.items()}
_its = [v["it"] for d in LINES.values() for v in d.values()]
IT_AVG = sum(_its) / len(_its) if _its else 22.5
def it_ratio(team, w):
    v = (LINES.get(w) or {}).get(team)
    return v["it"] / IT_AVG if v else None
VEGAS_B = {}
EFF_K = 8
POSI = {"QB": 0, "RB": 1, "WR": 2, "TE": 3}
def backtest():
    rows = []
    for n, p in P.items():
        if p["pos"] not in ("QB", "RB", "WR", "TE"):
            continue
        wk = {int(k): v for k, v in p["wk"].items() if v}
        e = USAGE.get(norm(n)) or {}
        xw = {x["w"]: league_xpts(x["xs"]) for x in e.get("weeks", []) if x.get("xs")}
        for W in sorted(wk):
            if W >= CUR:
                continue
            prior = [wk[k] for k in sorted(wk) if k < W]
            if len(prior) < 3:
                continue
            xp = [xw[k] for k in sorted(xw) if k < W]
            if len(xp) < 3:
                continue
            avg_, rec_ = sum(prior) / len(prior), sum(prior[-4:]) / len(prior[-4:])
            # same math as the live model: non-TD usage x shrunk yards/catch efficiency + expected TDs only
            pw_ = [x for x in e.get("weeks", []) if x.get("xs") and x["w"] < W]
            xtd_ = [x["xs"]["pass_touchdown_exp"] * SC.get("4", 0) + x["xs"]["rush_touchdown_exp"] * SC.get("25", 0) + x["xs"]["rec_touchdown_exp"] * SC.get("43", 0) for x in pw_]
            atd_ = [x.get("ptd", 0) * SC.get("4", 0) + x.get("rutd", 0) * SC.get("25", 0) + x.get("retd", 0) * SC.get("43", 0) for x in pw_]
            nx_ = [xw[x["w"]] - t for x, t in zip(pw_, xtd_)]; na_ = [league_pts(x) - t for x, t in zip(pw_, atd_)]
            kk = {"QB": 12, "RB": 16}.get(p["pos"], 8); g_ = len(pw_)
            eff_ = max(0.75, min(1.35, 1 + (sum(na_) / max(0.1, sum(nx_)) - 1) * g_ / (g_ + kk)))
            m2 = lambda a: 0.5 * sum(a) / len(a) + 0.5 * sum(a[-4:]) / len(a[-4:])
            xf_ = m2(nx_) * eff_ + m2(xtd_)
            ux = next((x for x in e.get("weeks", []) if x["w"] == W), None)
            tm = None
            if ux:   # his team that week = whoever was playing his opponent
                o_ = TEAMFIX.get(ux.get("opp"), ux.get("opp"))
                tm = next((t for t, v in (LINES.get(W) or {}).items() if TEAMFIX.get(v["opp"], v["opp"]) == o_), None)
            itr = it_ratio(tm, W) if tm else None
            dfn = TEAMFIX.get(ux.get("opp"), ux.get("opp")) if ux else None
            mfrac = afpa_upto(W).get((dfn, p["pos"]), 0.0) if dfn else 0.0
            rows.append((avg_, rec_, xf_, wk[W], POSI[p["pos"]], itr if itr else 0.0, mfrac))
    if len(rows) < 200:
        return None
    X = np.array(rows)
    best = None
    for a in np.arange(0, 1.01, 0.05):
        for b in np.arange(0, 1.01 - a, 0.05):
            c = 1 - a - b
            pred = a * X[:, 0] + b * X[:, 1] + c * X[:, 2]
            mae = float(np.abs(pred - X[:, 3]).mean())
            if best is None or mae < best[0]:
                best = (mae, a, b, c)
    mae_avg = float(np.abs(X[:, 0] - X[:, 3]).mean())
    OLD = np.array([0.375, 0.3125, 0.3125]); fit = np.array(best[1:])
    HP = ROOT / "data" / "history_fit.json"
    HIST = json.loads(HP.read_text()) if HP.exists() else None
    prior_w = np.array([HIST["w_avg"], HIST["w_recent"], HIST["w_xfp"]]) if HIST else OLD
    use = 0.7 * prior_w + 0.3 * fit   # 4 past seasons (~15,000 player-weeks) set the base; this season nudges it
    mae_use = float(np.abs(X[:, :3] @ use - X[:, 3]).mean())
    # matchup: how strong should the defense adjustment be? (only games before each week, so no peeking)
    global MATCH_S, MATCH_CAP
    base_pred = X[:, :3] @ use
    mt = {"mae_none": round(float(np.abs(base_pred - X[:, 3]).mean()), 3)}
    bestm = (mt["mae_none"], 0.0, 0.2)
    for s_ in np.arange(0, 2.01, 0.1):
        for cap in (0.1, 0.15, 0.2, 0.25, 0.3):
            pr_ = base_pred * np.clip(1 + s_ * X[:, 6], 1 - cap, 1 + cap)
            e_ = float(np.abs(pr_ - X[:, 3]).mean())
            if e_ < bestm[0] - 1e-9:
                bestm = (e_, float(s_), cap)
    MATCH_S = round(0.7 * (HIST["match_s"] if HIST else 0.3) + 0.3 * bestm[1], 2); MATCH_CAP = 0.15   # 4-season fit sets the base
    mt.update(mae_best=round(bestm[0], 3), strength=MATCH_S, cap=MATCH_CAP)
    # Vegas: does a high implied team total predict beating the projection, beyond the defense matchup?
    vg = {}
    pred = base_pred * np.clip(1 + MATCH_S * X[:, 6], 1 - MATCH_CAP, 1 + MATCH_CAP)
    for pos, i in POSI.items():
        m_ = (X[:, 4] == i) & (X[:, 5] > 0) & (pred > 2)
        if m_.sum() < 40:
            continue
        lx, ly = np.log(X[m_, 5]), np.log(np.clip(X[m_, 3], 0.5, None) / pred[m_])
        b = float(np.cov(lx, ly)[0, 1] / max(1e-9, np.var(lx, ddof=1)))
        b = max(0.0, min(1.5, b * m_.sum() / (m_.sum() + 150)))   # shrink toward no effect when the sample is small
        before_ = float(np.abs(pred[m_] - X[m_, 3]).mean()); after_ = float(np.abs(pred[m_] * X[m_, 5] ** b - X[m_, 3]).mean())
        if after_ > before_:
            b = 0.0; after_ = before_
        hb = ((HIST or {}).get("vegas") or {}).get(pos, {}).get("b")
        VEGAS_B[pos] = round(0.7 * hb + 0.3 * b, 2) if hb is not None else round(b, 2)
        vg[pos] = {"n": int(m_.sum()), "elasticity": round(b, 2), "mae_without": round(before_, 2), "mae_with": round(after_, 2)}
    old = 0.375 * X[:, 0] + 0.3125 * X[:, 1] + 0.3125 * X[:, 2]
    return {"n": len(rows), "mae_season_avg": round(mae_avg, 2), "mae_old_mix": round(float(np.abs(old - X[:, 3]).mean()), 2),
            "mae_best": round(best[0], 2), "mae_used": round(mae_use, 2), "w_avg": round(float(use[0]), 2), "w_recent": round(float(use[1]), 2), "w_xfp": round(float(use[2]), 2),
            "fit_avg": round(float(best[1]), 2), "fit_recent": round(float(best[2]), 2), "fit_xfp": round(float(best[3]), 2), "vegas": vg, "matchup": mt, "history": {k: HIST[k] for k in ("n", "seasons", "w_avg", "w_recent", "w_xfp", "match_s", "mae_season_avg", "mae_with_matchup")} if HIST else None}
BT = backtest()
BW = (0.3, 0.25, 0.25) if not BT else tuple(0.8 * BT[k] for k in ("w_avg", "w_recent", "w_xfp"))   # ESPN's rest-of-season number keeps the other 0.2
print("backtest:", BT)

# who actually played each past week (from saved box scores), so a real 0-point game counts when grading
PLAYED = set()
try:
    _lp0 = ROOT / "data" / LID / "lineups.json"
    if _lp0.exists():
        for wk_, wkd in json.loads(_lp0.read_text()).items():
            if wk_ != "_slots":
                for rows in wkd.values():
                    PLAYED.update((int(wk_), r[0]) for r in rows if r[3])
except Exception:
    pass
def actual(n, W):
    """Points he really scored that week, 0 if he played and scored nothing, None if he didn't play (or we can't tell)."""
    p_ = P.get(n)
    if not p_:
        return None
    a_ = (p_.get("wk") or {}).get(str(W))
    if a_:
        return a_
    return 0.0 if (W, p_.get("id")) in PLAYED else None
# ---------------- how much to trust us vs ESPN this week, learned from past graded weeks ----------------
STACK, STACK_N = {}, {}
_ap = ROOT / "data" / LID / "proj_archive.json"
if _ap.exists():
    _arch = json.loads(_ap.read_text()); _rows = {}
    for wk_s, sn in _arch.items():
        W = int(wk_s)
        if W >= CUR:
            continue
        for n, vals in sn["players"].items():
            m_, e_ = vals[0], vals[1]
            act = actual(n, W)
            if act is not None and e_ is not None and n in P:
                _rows.setdefault(P[n]["pos"], []).append((m_, e_, act))
    for pos, R_ in _rows.items():
        A_ = np.array(R_)
        best = min(np.arange(0, 1.01, 0.05), key=lambda w_: float(np.abs(w_ * A_[:, 0] + (1 - w_) * A_[:, 1] - A_[:, 2]).mean()))
        n_ = len(R_); STACK[pos] = round((n_ * float(best) + 20 * 0.5) / (n_ + 20), 2); STACK_N[pos] = n_   # shrink toward 50/50
print("our weight vs ESPN this week:", STACK or "50/50 (no graded weeks yet)")
# position bias: if the blended projection keeps running high or low at a position, nudge it (last 6 graded weeks, shrunk hard)
BIAS = {}
if _ap.exists():
    _b = {}
    for wk_s, sn in _arch.items():
        W = int(wk_s)
        if W >= CUR or W < CUR - 6:
            continue
        for n, vals in sn["players"].items():
            m_, e_ = vals[0], vals[1]; s_ = vals[2] if len(vals) > 2 else None
            act = actual(n, W)
            if act is None or n not in P or e_ is None:
                continue
            wm = STACK.get(P[n]["pos"], 0.5); bl = wm * m_ + (1 - wm) * e_
            o_ = vals[3] if len(vals) > 3 else None
            oth = [x for x in (s_, o_) if x is not None]
            if oth: bl = (2 * bl + sum(oth)) / (2 + len(oth))
            _b.setdefault(P[n]["pos"], []).append(act - bl)
    for pos, L_ in _b.items():
        BIAS[pos] = round(sum(L_) / len(L_) * len(L_) / (len(L_) + 60), 2)   # 60 = needs a real sample before it moves much
print("position bias fix:", BIAS or "none yet (needs graded weeks)")

# ---------------- validated rules from the 1,100-row blind review (each held up across 2022-2024) ----------------
def _uw(n):
    return [x for x in (USAGE.get(norm(n)) or {}).get("weeks", []) if x["w"] < CUR]
# 1) backup QB now starting: judge him only on games where he actually played QB (15+ attempts)
QBSTART = {}
for n, p in P.items():
    if p["pos"] != "QB":
        continue
    u = _uw(n); real_ = [x for x in u if (x.get("att") or 0) >= 15]; low = [x for x in u if (x.get("att") or 0) < 15]
    if low and len(real_) >= 1 and (u[-1].get("att") or 0) >= 15:
        pts_ = [p["wk"].get(str(x["w"])) for x in real_ if p["wk"].get(str(x["w"]))]
        if pts_:
            QBSTART[n] = round(sum(pts_) / len(pts_), 1)
            AVG[n] = QBSTART[n]
# 2) left last game early (snaps under half his usual) -> -23% next game
HURT_LAST = {}
for n, p in P.items():
    if p["pos"] not in SKILL:
        continue
    u = [x for x in _uw(n) if x.get("snap") is not None]
    if len(u) >= 4 and u[-1]["w"] == max((x["w"] for x in u), default=0):
        med = sorted(x["snap"] for x in u[:-1])[len(u[:-1]) // 2]
        if med >= 40 and u[-1]["snap"] < 0.5 * med:
            HURT_LAST[n] = (u[-1]["w"], u[-1]["snap"], med)
# 4) the team's regular QB (most real starts) and whether he's out
TEAM_QB = {}
for n, p in P.items():
    if p["pos"] == "QB":
        st_ = sum(1 for x in _uw(n) if (x.get("att") or 0) >= 15)
        if st_ >= 3 and st_ > TEAM_QB.get(p["nfl"], ("", 0))[1]:
            TEAM_QB[p["nfl"]] = (n, st_)
QB_WK = {}   # team -> {week: QB who started (15+ attempts)}
for n, p in P.items():
    if p["pos"] == "QB":
        for x in _uw(n):
            if (x.get("att") or 0) >= 15 and x.get("w"):
                QB_WK.setdefault(p["nfl"], {})[int(x["w"])] = n
NOW_QB = {t: d_[max(d_)] for t, d_ in QB_WK.items() if d_}   # whoever started their most recent game
print(f"rules: {len(QBSTART)} QBs judged on real starts, {len(HURT_LAST)} left last game early, {len(TEAM_QB)} team QBs known")

# ---------------- D/ST: the opponent's Vegas expected score is what predicts defense points (2022-25: past D/ST average predicts ~nothing) ----------------
OPP_IT = {}   # each offense's average implied points this season (for weeks without a line yet)
for w_, d_ in LINES.items():
    for t_, v_ in d_.items():
        OPP_IT.setdefault(t_, []).append(v_["it"])
OPP_IT = {t: sum(v) / len(v) for t, v in OPP_IT.items()}
_dst = [p["avg"] for p in P.values() if p["pos"] == "D" and p["avg"]]
DST_SCALE = (sorted(_dst)[len(_dst) // 2] / 5.0) if _dst else 1.0   # this league's D/ST scoring vs the standard the fit used
_k = [p["avg"] for p in P.values() if p["pos"] == "K" and p["avg"]]
K_SCALE = (sorted(_k)[len(_k) // 2] / 7.9) if _k else 1.0
# trained D/ST and kicker models (scripts/fit_dk.py, refit every Tuesday on nflverse history)
try:
    DK = json.loads((ROOT / "data" / "dk_model.json").read_text())
except Exception:
    DK = None
DOMES = {"ARI", "ATL", "DAL", "DET", "HOU", "IND", "LV", "LAR", "LAC", "MIN", "NO"}
DKFIX = {"WSH": "WAS", "JAC": "JAX"}
def _dk_team(t):
    return (DK or {}).get("teams", {}).get(DKFIX.get(t, t), {})
def _dk_z(m, feats):
    return [(feats.get(x, m_) - m_) / s_ for x, m_, s_ in zip(m["x"], m["mu"], m["sd"])]
def _backup_starting(team, w):
    tq_ = TEAM_QB.get(team)
    if not tq_:
        return 0
    a_ = (AVAIL.get(tq_[0]) or {}).get(str(w))
    return 1 if a_ is not None and a_ < 0.5 else 0
def dk_feats(team, w):
    g = None
    for p_ in P.values():
        if p_["nfl"] == team:
            g = opp(p_, w); break
    if not g or g == "?":
        return None
    o = g.lstrip("@"); home = 0 if g.startswith("@") else 1
    it_t = ((LINES.get(w) or {}).get(team) or {}).get("it") or OPP_IT.get(team)
    it_o = ((LINES.get(w) or {}).get(o) or {}).get("it") or OPP_IT.get(o)
    if it_t is None or it_o is None:
        return None
    venue = team if home else o
    dome = 1 if venue in DOMES else 0
    wx = (LINES.get(w) or {}).get(team) or {}
    _g = None if dome or wx.get("wind") is not None else _wx_game(team, w)   # schedule wind is blank before the game: use this week's forecast
    wind = 0.0 if dome else float(wx.get("wind") or (_g or {}).get("wind") or 8.0)
    cold = 1 if (not dome and wx.get("temp") is not None and float(wx["temp"]) <= 32) else 0
    f = {"it": it_t, "opp_it": it_o, "spread": it_t - it_o, "home": home, "dome": dome, "wind": wind, "cold": cold, "opp_backup": _backup_starting(o, w)}
    me_, op_ = _dk_team(team), _dk_team(o)
    lr = DK.get("league_rates", {})
    for k in ("dd_sack", "dd_int", "dd_fr", "dd_ya", "kk_fga", "kk_stall", "kk_acc", "od_fga"):
        f[k] = me_.get(k, lr.get(k, 0)) if k != "od_fga" else me_.get(k, lr.get("od_fga", 0))
    for k in ("oo_sack", "oo_int", "oo_fum", "oo_ya"):
        f[k] = op_.get(k, lr.get(k, 0))
    return f
_DK_LVL = {}
def dk_level(pos):
    """Match the model's average to what D/STs and kickers actually score in this league this season."""
    if pos not in _DK_LVL:
        fn = _dk_dst_raw if pos == "D" else _dk_k_raw
        mod = [fn(p_["nfl"], CUR) for p_ in P.values() if p_["pos"] == pos]
        mod = [x for x in mod if x is not None]
        act = [v for p_ in P.values() if p_["pos"] == pos for v in (p_.get("wk") or {}).values() if v is not None]
        _DK_LVL[pos] = max(0.8, min(1.25, (sum(act) / len(act)) / (sum(mod) / len(mod)))) if mod and len(act) > 40 else 1.0
    return _DK_LVL[pos]
# this week's game-window forecast (props_lab weather(): rain chance over kickoff hour + 3, snow flag)
_WXN = json.loads((ROOT / "data" / "wx_now.json").read_text()) if (ROOT / "data" / "wx_now.json").exists() else {}
_WXFIX = {"LAR": "LA", "WSH": "WAS", "JAC": "JAX", "LVR": "LV"}
def _wx_game(team, w):
    if str(w) != str(_WXN.get("week")):
        return None
    t = _WXFIX.get(team, team)
    return next((g for g in (_WXN.get("games") or {}).values() if t in (g.get("home"), g.get("away")) and g.get("outdoor")), None)
def _rain_mult(team, w, pos):
    """research/wx_score (2012-26, on top of fit_dk's wind/cold terms): rain 2mm+ D/ST +8%, kicker -6.5% (-10% with wind 10+),
    snow kicker -16%. Scaled by the forecast rain chance; under 40% ignored."""
    g = _wx_game(team, w)
    if not g:
        return 1.0
    if g.get("snow"):
        return 0.84 if pos == "K" else 1.0
    pr_ = (g.get("rain") or 0) / 100
    if pr_ < 0.4:
        return 1.0
    if pos == "D":
        return 1 + 0.08 * pr_
    return 1 - (0.10 if (g.get("wind") or 0) >= 10 else 0.065) * pr_
def dk_dst(team, w):
    r_ = _dk_dst_raw(team, w)
    return None if r_ is None else r_ * dk_level("D") * _rain_mult(team, w, "D")
def dk_k(team, w):
    r_ = _dk_k_raw(team, w)
    return None if r_ is None else r_ * dk_level("K") * _rain_mult(team, w, "K")
def _dk_dst_raw(team, w):
    f = dk_feats(team, w)
    if not f or not DK:
        return None
    m = DK["dst"]; z = _dk_z(m, f); W_ = m["w"]
    part = {y: math.exp(c["icpt"] + sum(a * b for a, b in zip(c["coef"], z))) for y, c in m["parts"].items()}
    pa = m["pa"]["icpt"] + sum(a * b for a, b in zip(m["pa"]["coef"], z))
    cdf = lambda x: 0.5 * (1 + math.erf((x - pa) / (m["pa_sd"] * math.sqrt(2))))
    tier = sum((cdf(hi + 0.5) - cdf(lo - 0.5 if lo > 0 else -99)) * W_["pa"].get(k, 0) for lo, hi, k in m["tiers"])
    if m.get("ya") and W_.get("ya"):   # yards allowed tiers (ESPN scores these too)
        ya = m["ya"]["icpt"] + sum(a * b for a, b in zip(m["ya"]["coef"], z))
        cdy = lambda x: 0.5 * (1 + math.erf((x - ya) / (m["ya_sd"] * math.sqrt(2))))
        tier += sum((cdy(hi + 0.5) - cdy(lo - 0.5)) * W_["ya"].get(k, 0) for lo, hi, k in m["ya_tiers"])
    return max(0.0, W_["sack"] * part["y_sack"] + W_["int"] * part["y_int"] + W_["fr"] * part["y_fr"] + W_["td"] * part["y_td"] + W_["sfb"] * part["y_sfb"] + tier)
def _dk_k_raw(team, w):
    f = dk_feats(team, w)
    if not f or not DK:
        return None
    m = DK["k"]; z = _dk_z(m, f)
    return max(0.0, m["icpt"] + sum(a * b for a, b in zip(m["coef"], z)))
def k_proj(p, w):
    """Kickers: own team's Vegas expected score + a little of his own average (2022-25 backtest)."""
    if not opp(p, w):
        return None
    if DK:
        k_ = dk_k(p["nfl"], w)
        if k_ is not None:
            return k_
    it = ((LINES.get(w) or {}).get(p["nfl"]) or {}).get("it") or OPP_IT.get(p["nfl"])
    if it is None:
        return None
    return max(0.0, K_SCALE * (3.6 + 0.07 * (p["avg"] / max(K_SCALE, 0.1)) + 0.17 * it))
def dst_proj(p, w):
    g = opp(p, w)
    if not g or g == "?":
        return None
    if DK:
        d_ = dk_dst(p["nfl"], w)
        if d_ is not None:
            return d_
    o = g.lstrip("@")
    it = ((LINES.get(w) or {}).get(o) or {}).get("it") or OPP_IT.get(o)
    if it is None:
        return None
    return max(0.0, DST_SCALE * (5.3 - 0.6 * (it - 22)))

def nxt_game(p):
    return next((w for w in WKS if opp(p, w)), None)
# ---------------- Sleeper's projections for this week (3rd opinion) ----------------
_sp = ROOT / "data" / "sleeper_proj.json"
SLP = {}
if _sp.exists():
    _sj = json.loads(_sp.read_text())
    if int(_sj.get("week") or 0) == CUR:
        _byname = {}
        for key, st_ in _sj.get("players", {}).items():
            nm_, tm_ = key.split("|")
            pts_ = (st_.get("pass_yd", 0) * SC.get("3", 0) + st_.get("pass_td", 0) * SC.get("4", 0) + st_.get("pass_int", 0) * SC.get("20", 0) +
                    st_.get("rush_yd", 0) * SC.get("24", 0) + st_.get("rush_td", 0) * SC.get("25", 0) + st_.get("rec", 0) * SC.get("53", 0) +
                    st_.get("rec_yd", 0) * SC.get("42", 0) + st_.get("rec_td", 0) * SC.get("43", 0) + st_.get("fum_lost", 0) * SC.get("72", 0) +
                    (st_.get("pass_2pt", 0) + st_.get("rush_2pt", 0) + st_.get("rec_2pt", 0)) * SC.get("19", 2))
            _byname.setdefault(norm(nm_), []).append((TEAMFIX.get(tm_, tm_), round(pts_, 2)))
        for n, p in P.items():
            c_ = _byname.get(norm(n)) or []
            hit = [v for t_, v in c_ if t_ == p["nfl"]] or ([c_[0][1]] if len(c_) == 1 else [])
            if hit:
                SLP[n] = hit[0]
print(f"sleeper projections matched: {len(SLP)}")

# ---------------- sportsbook player props -> fantasy points (4th opinion) ----------------
_pp = ROOT / "data" / "props.json"
PROPS = {}
if _pp.exists():
    _pj = json.loads(_pp.read_text())
    if int(_pj.get("week") or 0) == CUR:
        _pn = {norm(k): v for k, v in _pj.get("players", {}).items()}
        for n, p in P.items():
            x = _pn.get(norm(n))
            if not x:
                continue
            need = {"QB": "pass_yds", "RB": "rush_yds", "WR": "rec_yds", "TE": "rec_yds"}.get(p["pos"])
            if not need or need not in x:
                continue
            tds = -math.log(1 - x["td_p"]) if x.get("td_p") else 0.0   # anytime-TD odds -> expected rush/rec TDs
            pts_ = (x.get("pass_yds", 0) * SC.get("3", 0) + x.get("pass_tds", 0) * SC.get("4", 0) + (0.75 * SC.get("20", 0) if p["pos"] == "QB" else 0) +
                    x.get("rush_yds", 0) * SC.get("24", 0) + x.get("rec", 0) * SC.get("53", 0) + x.get("rec_yds", 0) * SC.get("42", 0) + tds * SC.get("25", 6))
            PROPS[n] = round(pts_, 2)
print(f"sportsbook props matched: {len(PROPS)}")

# ---------------- Kalshi ladders (refreshed every run) -> implied stat medians -> overlay on the props opinion ----------------
_kp = ROOT / "data" / "kalshi.json"
KSTAT = {}
if _kp.exists():
    try:
        _kj = json.loads(_kp.read_text())
        _km = {"Pass yds": ("pass_yds", 1.02), "Rush yds": ("rush_yds", 1.08), "Rec yds": ("rec_yds", 1.08), "Catches": ("rec", 1.03), "Pass TDs": ("pass_tds", 1.0)}
        for k_, x_ in (_kj.get("props") or {}).items():
            st_ = {}
            for mk_, (nm_, skew_) in _km.items():
                rungs = sorted([(q["strike"], ((q.get("ask") or 0) + (q.get("bid") or q.get("ask") or 0)) / 2) for q in x_.get(mk_, []) if q.get("strike") is not None and q.get("ask")])
                # P(over strike) falls as the strike rises: find where it crosses 50% (the median), then mean ~ median x skew
                for (s0, p0), (s1, p1) in zip(rungs, rungs[1:]):
                    if p0 >= 0.5 >= p1 and p0 != p1:
                        st_[nm_] = round((s0 + (p0 - 0.5) / (p0 - p1) * (s1 - s0)) * skew_, 2); break
            if st_:
                KSTAT[k_] = st_
    except Exception as ex_:
        print("kalshi stats failed", ex_)
_k_used = 0
for n, p in P.items():
    ks_ = KSTAT.get(norm(n))
    need = {"QB": "pass_yds", "RB": "rush_yds", "WR": "rec_yds", "TE": "rec_yds"}.get(p["pos"])
    if not ks_ or not need or need not in ks_:
        continue
    base_ = dict((_pn.get(norm(n)) if "_pn" in dir() and _pn else {}) or {})
    base_.update(ks_)   # Kalshi is fresher than the weekly sportsbook pull
    tds = -math.log(1 - base_["td_p"]) if base_.get("td_p") else (0.35 if p["pos"] in ("RB", "WR", "TE") else 0.15)
    pts_ = (base_.get("pass_yds", 0) * SC.get("3", 0) + base_.get("pass_tds", 0) * SC.get("4", 0) + (0.75 * SC.get("20", 0) if p["pos"] == "QB" else 0) +
            base_.get("rush_yds", 0) * SC.get("24", 0) + base_.get("rec", 0) * SC.get("53", 0) + base_.get("rec_yds", 0) * SC.get("42", 0) + tds * SC.get("25", 6))
    PROPS[n] = round(pts_, 2); _k_used += 1
print(f"kalshi lines folded into props: {_k_used}")

# ---------------- v2 player model (usage + Vegas + defense + teammate injuries + weather; 2-6% better than v1 on 2023-25) ----------------
V2P = {}
try:
    sys.path.insert(0, str(ROOT / "scripts"))
    from props_v2 import V2 as _V2
    _d2 = json.loads((ROOT / "data" / "prop_dists_v2.json").read_text())
    _outs = {norm(n) for n, p in P.items() if p.get("inj") in ("OUT", "INJURY_RESERVE", "DOUBTFUL", "SUSPENSION")}
    _v2 = _V2(_U, _d2, CUR, out_keys=_outs, key=norm)
    _UK = {norm(v_["name"]): v_ for v_ in USAGE.values()}
    for n, p in P.items():
        u_ = _UK.get(norm(n))
        if not u_ or p["pos"] not in ("QB", "RB", "WR", "TE") or not opp(p, CUR):
            continue
        g_ = lambda st: (_v2.our_mean(u_, st) or 0.0)
        pos = p["pos"]
        if pos == "QB":
            if _v2.our_mean(u_, "pass_yds") is None:
                continue
            pts_ = g_("pass_yds") * SC.get("3", 0) + g_("pass_tds") * SC.get("4", 0) + 0.75 * SC.get("20", 0) + g_("rush_yds") * SC.get("24", 0) + g_("td") * SC.get("25", 6)
        else:
            main_ = "rush_yds" if pos == "RB" else "rec_yds"
            if _v2.our_mean(u_, main_) is None:
                continue
            pts_ = (g_("rush_yds") * SC.get("24", 0) if pos in ("RB", "WR") else 0) + g_("rec") * SC.get("53", 0) + g_("rec_yds") * SC.get("42", 0) + g_("td") * SC.get("25", 6)
        V2P[n] = round(pts_, 2)
except Exception as ex_:
    print("v2 projections unavailable", ex_)
print(f"v2 projections: {len(V2P)}")

# ---------------- FantasyPros consensus (top players only) -> 5th opinion ----------------
_fpp = ROOT / "data" / "fp_proj.json"
FPC = {}
if _fpp.exists():
    _fj = json.loads(_fpp.read_text())
    if int(_fj.get("week") or 0) == CUR:
        _fb = {}
        for key, st_ in _fj.get("players", {}).items():
            nm_, tm_ = key.split("|")
            pts_ = (st_.get("pass_yds", 0) * SC.get("3", 0) + st_.get("pass_tds", 0) * SC.get("4", 0) + st_.get("pass_ints", 0) * SC.get("20", 0) +
                    st_.get("rush_yds", 0) * SC.get("24", 0) + st_.get("rush_tds", 0) * SC.get("25", 0) + st_.get("rec_att", 0) * SC.get("53", 0) +
                    st_.get("rec_yds", 0) * SC.get("42", 0) + st_.get("rec_tds", 0) * SC.get("43", 0) + st_.get("fumbles", 0) * SC.get("72", 0))
            _fb.setdefault(norm(nm_), []).append((TEAMFIX.get(tm_, tm_), round(pts_, 2)))
        for n, p in P.items():
            c_ = _fb.get(norm(n)) or []
            hit = [v for t_, v in c_ if t_ == p["nfl"]] or ([c_[0][1]] if len(c_) == 1 else [])
            if hit:
                FPC[n] = hit[0]
print(f"fantasypros consensus matched: {len(FPC)}")

# ---------------- usage correction: snap % last game (stand-in for routes run), season target share, RB carry share ----------------
# research/stats_agent (Dec 2026): on 2019-2025 nflverse, held out by season, this cut next-game MAE WR 1.35%, TE 2.0%, RB 1.3%, QB 0.9%
# (better in all 7 seasons each). True route % only adds ~0.2% more and isn't free in-season; TPRR/YPRR/WOPR add nothing once these are in.
_uap = ROOT / "data" / "usage_adj.json"
UADJ = json.loads(_uap.read_text())["pos"] if _uap.exists() else {}
USAGE_ADJ = {}
_REC = SC.get("53", 1.0)   # fitted on full PPR; scale the add-on part in leagues that pay less per catch


def usage_adj(n, p, pr, blend):
    cf = UADJ.get(p["pos"])
    u = [x for x in (USAGE.get(norm(n)) or {}).get("weeks", []) if x["w"] < CUR and x.get("snap") is not None]
    if not cf or len(u) < 3 or blend <= 0:
        return None
    s1 = u[-1]["snap"]
    med = sorted(x["snap"] for x in u[:-1])[len(u[:-1]) // 2]
    if s1 < 0.5 * med:   # left his last game hurt: HURT_LAST already handles the next game, and it says nothing about his role after
        s1 = med
    # keep inputs inside the range the fit saw (a 40% target share is off the chart and would pull a WR1 down too hard)
    f = {"snap_l1": s1 / 100, "tsh_avg": min(0.30, (pr.get("tsh") or 0) / 100), "csh_l3": min(0.75, (pr.get("csh3") or 0) / 100)}
    mult, add = 1.0, 0.0
    for k, c in cf["coef"].items():
        d = f[k] - cf["means"][k]
        mult += c["mult"] * d; add += c["add"] * d
    if p["pos"] != "QB":
        add *= 0.6 + 0.4 * min(1.0, _REC)
    return max(0.0, blend * max(0.75, min(1.30, mult)) + add)


V = {}
for n, p in P.items():
    r = recent(p)
    pr = PROF.get(n, {})
    xf = None
    if pr.get("xfp") is not None:
        xf = 0.5 * pr["xfp"] + 0.5 * pr.get("xfp4", pr["xfp"])
        g_ = pr.get("games_x") or pr.get("games") or 0
        if pr.get("xfp_ntd") is not None:
            # non-TD usage x his yards/catch efficiency (sticky, shrunk; RB rushing is noisier) + expected TDs only (TD luck ignored)
            kk = {"QB": 12, "RB": 16}.get(p["pos"], 8)
            eff = max(0.75, min(1.35, 1 + (pr["eff_ntd"] - 1) * g_ / (g_ + kk)))
            ntd = 0.5 * pr["xfp_ntd"] + 0.5 * pr["xfp_ntd4"]; td = 0.5 * pr["xfp_td"] + 0.5 * pr["xfp_td4"]
            xf = ntd * eff + td
        elif pr["xfp"] > 0 and pr.get("fpoe") is not None:
            ratio_ = (pr["xfp"] + pr["fpoe"]) / pr["xfp"]
            xf *= max(0.75, min(1.35, 1 + (ratio_ - 1) * g_ / (g_ + EFF_K)))
    parts = [(BW[0], AVG[n])] + ([(BW[1], r)] if r is not None else []) + ([(BW[2], xf)] if xf else []) + ([(0.2, pr["espn_ros_pg"])] if pr.get("espn_ros_pg") else [])
    parts = [x for x in parts if x[0] > 0] or [(1, p["avg"])]
    if p["pos"] in ("D", "K"):   # one huge D/ST game shouldn't drive the number: lean on the median game and ESPN's rest-of-season
        gs = sorted(v_ for v_ in p["wk"].values() if v_)
        med = gs[len(gs) // 2] if gs else p["avg"]
        gl_ = games_left(p, 17)
        er = p["espn_ros"] / gl_ if p.get("espn_ros") and gl_ else None
        if er is not None and not (0.35 * max(p["avg"], 1) <= er <= 2.5 * max(p["avg"], 1)):
            er = None
        parts = [(0.45, med), (0.15, p["avg"])] + ([(0.4, er)] if er is not None else [])
    blend = sum(w_ * x for w_, x in parts) / sum(w_ for w_, _ in parts)
    if pr.get("trend") and n not in ROLE:  # usage going up or down lately moves value up to 10% (a role change already covers it)
        blend *= max(0.9, min(1.1, 1 + 0.4 * (pr["trend"] - 1)))
    ua = usage_adj(n, p, pr, blend)
    if ua is not None:
        USAGE_ADJ[n] = (round(blend, 1), round(ua, 1))
        blend = ua
    fi = FILLIN.get(n)
    if fi:   # his points came with the starter out; the starter's back, so value him as the backup he is now
        blend = min(blend, fi["with_pg"]) if fi["with_pg"] is not None else blend * 0.4
    base = OVR.get(n, blend)
    av = AVAIL.get(n)
    if av and av.get("v") and av.get("manual"):
        base = av["v"]
    v, q = {}, {}
    for w in WKS:
        if not opp(p, w):
            v[w], q[w] = 0.0, 0.0
            continue
        rk = opp_rank(p, w)
        f = opp_factor(p, w)
        itr = it_ratio(p["nfl"], w)
        vf = itr ** VEGAS_B.get(p["pos"], 0) if itr else 1.0   # Vegas implied team points, only as much as the backtest says it helps
        mine_ = round(base * f * vf, 2)
        if p["pos"] == "K":
            kp_ = k_proj(p, w)
            if kp_ is not None:
                mine_ = round(0.8 * kp_ + 0.2 * base, 2)
        if p["pos"] == "D":
            dp_ = dst_proj(p, w)
            if dp_ is not None:
                mine_ = round(0.8 * dp_ + 0.2 * base, 2)   # mostly the opponent's expected score; a little of his own history
        if w == CUR and p.get("proj") is not None:
            wm = STACK.get(p["pos"], 0.5)   # our weight vs ESPN's for this week, learned from graded weeks
            v[w] = round(wm * mine_ + (1 - wm) * p["proj"], 2) if p["proj"] > 0 else 0.0
            others = [x_[n] for x_ in (SLP, PROPS, FPC, V2P) if n in x_]
            if others and p["proj"] > 0:
                v[w] = round((2 * v[w] + sum(others)) / (2 + len(others)), 2)   # plain average with Sleeper + sportsbook props: consensus beats any one source
            if v[w] > 0 and BIAS.get(p["pos"]):
                v[w] = round(max(0.0, v[w] + BIAS[p["pos"]]), 2)
        elif w == CUR and (n in SLP or n in PROPS or n in FPC or n in V2P):
            others = [x_[n] for x_ in (SLP, PROPS, FPC, V2P) if n in x_]
            v[w] = round((mine_ + sum(others)) / (1 + len(others)), 2)
        else:
            v[w] = mine_
        if w == nxt_game(p) and n in HURT_LAST:
            v[w] = round(v[w] * 0.77, 2)   # left his last game early: these guys usually stay banged up
        if w == CUR and p["pos"] in ("WR", "TE") and (p.get("inj") == "QUESTIONABLE"):
            v[w] = round(v[w] * 0.85, 2)   # questionable WR/TE score less even when they play
        inj = p.get("inj") or "ACTIVE"
        if av:
            q[w] = float(av.get(str(w), 0))
            if w == CUR and p.get("proj") == 0: q[w] = 0.0
        elif inj in ("OUT", "INJURY_RESERVE", "SUSPENSION"):
            q[w] = 0.0
        elif inj == "DOUBTFUL":
            q[w] = 0.25 if w == CUR else 0.8
        elif inj == "QUESTIONABLE":
            q[w] = 0.75 if w == CUR else 0.95
        else:
            q[w] = 1.0
        if w == CUR and p.get("proj") == 0:
            q[w] = 0.0
    mc = None
    if opp(p, CUR):   # the model's own number for this week (before ESPN's projection is swapped in)
        itr = it_ratio(p["nfl"], CUR)
        mc = round(base * opp_factor(p, CUR) * (itr ** VEGAS_B.get(p["pos"], 0) if itr else 1.0), 2)
    V[n] = {"v": v, "q": q, "base": round(base, 1), "recent": None if r is None else round(r, 1), "model_cur": mc}


def ev(n, w):
    x = V.get(n)
    return x["v"][w] * x["q"][w] if x and w in x["v"] else 0.0




# WR/TE when the team's regular QB is out: -14% (scaled by the chance he sits)
for n, p in P.items():
    if p["pos"] not in ("WR", "TE") or n not in V:
        continue
    tq = TEAM_QB.get(p["nfl"])
    if not tq or tq[0] not in V or tq[0] == n:
        continue
    gw = [int(w) for w, v in p["wk"].items() if v and int(w) < CUR]
    share = (sum(1 for w in gw if QB_WK.get(p["nfl"], {}).get(w) == tq[0]) / len(gw)) if gw and QB_WK.get(p["nfl"]) else 1.0   # how much of his history came with the regular QB
    for w in WKS:
        sit = 1 - V[tq[0]]["q"][w]
        if sit > 0.25 and V[n]["v"][w] > 0:
            V[n]["v"][w] = round(V[n]["v"][w] * (1 - 0.14 * sit * share), 2)

# ---------------- backup bump: when a regular starter at his position sits, the backup scores more ----------------
# 10 past seasons: backups (projected under 7) averaged about +2.5 (WR), +4.7 (RB), +2.6 (TE) when a 12+ ppg teammate at the position sat.
BUMP = {"WR": 2.5, "RB": 4.5, "TE": 2.6}   # 2016-2025 (37k player-weeks)
BUMPED = {}
for n, p in P.items():
    if p["pos"] not in BUMP or n not in V:
        continue
    mates = [m for m, q_ in P.items() if m != n and q_["nfl"] == p["nfl"] and q_["pos"] == p["pos"] and m in V and AVG.get(m, q_["avg"]) >= 12]
    if not mates:
        continue
    for w in WKS:
        if not opp(p, w) or V[n]["v"][w] >= 7 or V[n]["v"][w] <= 0:
            continue
        sit = max((1 - V[m]["q"][w]) for m in mates)   # chance the main guy sits that week
        if sit >= 0.25:
            add = round(BUMP[p["pos"]] * sit, 2)
            V[n]["v"][w] = round(V[n]["v"][w] + add, 2)
            BUMPED.setdefault(n, []).append((w, add, max(mates, key=lambda m: 1 - V[m]["q"][w])))
print(f"backup bumps: {len(BUMPED)} players (e.g. " + ", ".join(f"{k} +{v[0][1]} Wk{v[0][0]} with {v[0][2]} out" for k, v in list(BUMPED.items())[:4]) + ")")

# ---------------- lineups ----------------
def lineup(names, w, on=None, detail=False):
    pl = sorted(((ev(n, w) if on is None else (V[n]["v"][w] if on(n) else 0.0), n, P[n]["pos"]) for n in names), reverse=True)
    used, tot, lu = set(), 0.0, []
    for s, k in SLOTS:
        c = k
        for val, n, pos in pl:
            if not c:
                break
            if n in used:
                continue
            if pos in ELIG.get(s, ()):
                used.add(n); tot += val; c -= 1
                if detail:
                    lu.append({"slot": s, "player": n, "pts": round(val, 1)})
    return (tot, lu) if detail else tot


def scen(rost):
    """Per team per week: list of (prob, lineup total) over the top uncertain players being in or out."""
    sc = {}
    for t, names in rost.items():
        sc[t] = {}
        for w in WKS:
            unc = sorted([n for n in names if 0 < V[n]["q"][w] < 1 and V[n]["v"][w] > 4], key=lambda n: -V[n]["v"][w])[:4]
            L = []
            for mask in range(1 << len(unc)):
                pr, on = 1.0, set()
                for i, n in enumerate(unc):
                    qq = V[n]["q"][w]
                    if mask >> i & 1:
                        pr *= qq; on.add(n)
                    else:
                        pr *= 1 - qq
                L.append((pr, lineup(names, w, lambda n: (n in on) if n in unc else V[n]["q"][w] >= 0.5)))
            sc[t][w] = L
    return sc


# ---------------- how much each team's score swings week to week (player by player, teammates move together) ----------------
CV = {"QB": 0.40, "RB": 0.55, "WR": 0.60, "TE": 0.65, "D": 0.65, "K": 0.45}
RHO = {frozenset(("QB", "WR")): 0.35, frozenset(("QB", "TE")): 0.30, frozenset(("QB", "RB")): 0.10, frozenset(("WR",)): -0.05, frozenset(("RB",)): -0.10, frozenset(("WR", "TE")): -0.05}
def p_sd(n, mu):
    pr = PROF.get(n) or {}
    g_, sd_ = pr.get("games") or 0, pr.get("sd")
    prior = CV.get(P[n]["pos"], 0.55) * max(mu, 1.0)
    if sd_ is None:
        return prior
    # his own game log, scaled to this week's projection, blended with a normal swing for his position
    own = sd_ * (mu / max(1.0, P[n]["avg"])) if P[n]["avg"] > 0 else prior
    return math.sqrt((g_ * own ** 2 + 4 * prior ** 2) / (g_ + 4))
_TSD = {}
def team_sd_raw(names, w):
    key = (tuple(sorted(names)), w)
    if key in _TSD:
        return _TSD[key]
    _, lu_ = lineup(names, w, detail=True)
    pl_ = [(x["player"], P[x["player"]]["pos"], P[x["player"]]["nfl"], p_sd(x["player"], x["pts"])) for x in lu_ if x["pts"] > 0]
    var = sum(sd_ ** 2 for *_, sd_ in pl_)
    for i in range(len(pl_)):
        for j in range(i + 1, len(pl_)):
            if pl_[i][2] == pl_[j][2]:
                var += 2 * RHO.get(frozenset((pl_[i][1], pl_[j][1])), 0) * pl_[i][3] * pl_[j][3]
    _TSD[key] = math.sqrt(max(var, 25))
    return _TSD[key]
# calibrate to how much teams in this league really swung week to week this season
_res = []
for t, tm in TEAMS.items():
    sc_ = [v for k, v in (tm.get("scores") or {}).items() if int(k) < CUR and v > 0]
    if len(sc_) >= 4:
        mu_ = sum(sc_) / len(sc_); _res += [x - mu_ for x in sc_]
EMP_SD = math.sqrt(sum(x * x for x in _res) / max(1, len(_res) - len(TEAMS))) if len(_res) > 30 else SD
_raw = [team_sd_raw(ROSTER[t], w) for t in TEAMS for w in WKS]
SD_K = EMP_SD / (sum(_raw) / len(_raw))
def team_sd(names, w):
    return SD_K * team_sd_raw(names, w)
print(f"weekly swing: league actual {EMP_SD:.1f}, player-level model avg {sum(_raw) / len(_raw):.1f} -> scale {SD_K:.2f}")

# ---------------- each manager's lineup habits: points lost to avoidable mistakes (bye/inactive starters, empty slots) ----------------
# Only counts mistakes anyone could have avoided with a playable bench guy. Normal hindsight misses don't count.
# Applied the same way to every team, mine included, from that team's own history.
LEAK, HABIT = {}, {}
try:
    _lp = ROOT / "data" / LID / "lineups.json"
    LU_ = json.loads(_lp.read_text()) if _lp.exists() else {}
    _need = {int(k): v for k, v in (LU_.get("_slots") or {}).items()}
    _tot = {}
    for wk_, wkd in LU_.items():
        if wk_ == "_slots" or int(wk_) >= CUR:
            continue
        for tid, rows in wkd.items():
            start = [r for r in rows if r[1] not in (20, 21)]
            bench = sorted([r for r in rows if r[1] == 20 and r[3]], key=lambda r: -r[2])
            holes = [r[1] for r in start if not r[3]]   # started a guy with no game (bye, inactive, out)
            filled = {}
            for r in start: filled[r[1]] = filled.get(r[1], 0) + 1
            for sid, c in _need.items():
                holes += [sid] * max(0, c - filled.get(sid, 0))   # empty slot
            lost, used = 0.0, set()
            for sid in holes:
                b = next((r for r in bench if r[0] not in used and sid in r[4]), None)
                if b:
                    used.add(b[0]); lost += max(0.0, b[2])
            d_ = _tot.setdefault(int(tid), [0.0, 0, 0])
            d_[0] += lost; d_[1] += 1; d_[2] += sum(1 for _ in holes) if lost > 0 else 0
    if _tot:
        lg_mean = sum(v[0] for v in _tot.values()) / max(1, sum(v[1] for v in _tot.values()))
        for t, (lost, n_, holes) in _tot.items():
            LEAK[t] = (lost + 4 * lg_mean) / (n_ + 4)   # shrink toward the league average until we have a few weeks
            HABIT[t] = {"lost_per_wk": round(lost / n_, 1), "weeks": n_, "mistakes": holes, "used": round(LEAK[t], 1)}
        print("lineup habits (pts lost per week):", {TNAME.get(t, t) if "TNAME" in globals() else t: v["lost_per_wk"] for t, v in HABIT.items()})
except Exception as ex_:
    print("lineup habits skipped", ex_)

IDS = sorted(TEAMS)
IX = {t: i for i, t in enumerate(IDS)}
W0 = np.array([TEAMS[t]["w"] + 0.5 * TEAMS[t].get("t", 0) for t in IDS], float)
PF0 = np.array([TEAMS[t]["pf"] for t in IDS], float)
REM = [m for m in M["sched"] if CUR <= m[0] <= REG]


# ---------------- live points this week (used by the season sim and the live card) ----------------
import datetime as _dtl
LV = M.get("live") or {}
_kick = KICK.get(CUR) or {}   # this week's kickoffs, in ESPN team codes (LAR, WSH)
def this_week_game(g_, k_):
    """Dec 15 2026: ESPN's scoreboard keeps showing LAST week's finished games until midweek. Those made every starter look done with 0 points,
    so from Tuesday on this week's matchups (and the title odds) were decided by nothing. Only trust a game that kicks off when this week's does."""
    if not g_ or not _kick:
        return g_
    if not k_:
        return None   # bye this week: the scoreboard game is from another week
    ts = lambda z: _dtl.datetime.fromisoformat(z.replace("Z", "+00:00"))
    try:
        return g_ if abs((ts(g_["kick"]) - ts(k_)).total_seconds()) < 3 * 86400 else None
    except Exception:
        return g_
PID = {p["id"]: n for n, p in P.items() if p.get("id") is not None}
_nowl = _dtl.datetime.now(_dtl.timezone.utc)
GAME_H = 3.25
def side_live(t):
    d_ = LV.get(str(t)) or {}
    rows, have, rem, var = [], 0.0, 0.0, 0.0
    n_pre = n_live = 0
    for pid, sid, pts, played in d_.get("rows") or []:
        if sid in (20, 21):
            continue
        n = PID.get(pid)
        nfl = P[n]["nfl"] if n else None
        k_ = _kick.get(nfl)
        proj = ev(n, CUR) if n else 0.0
        g_ = (M.get("nfl_now") or {}).get(nfl) or (M.get("nfl_now") or {}).get({"WAS": "WSH", "LA": "LAR"}.get(nfl or "", ""))
        g_ = this_week_game(g_, k_)
        gdet = None
        if g_:   # ESPN's real game status beats guessing from the kickoff time
            k_ = g_.get("kick") or k_
            gdet = g_.get("detail")
            if g_["state"] == "pre":
                state, frac = "pre", 1.0
            elif g_["state"] == "in":
                per, clk = int(g_.get("period") or 1), float(g_.get("clock") or 0)
                state, frac = "live", max(0.0, ((4 - per) * 900 + clk) / 3600) if per <= 4 else 0.02
            else:
                state, frac = "done", 0.0
        elif not k_:
            state, frac = ("done" if played else "bye"), 0.0
        else:
            el = (_nowl - _dtl.datetime.fromisoformat(k_.replace("Z", "+00:00"))).total_seconds() / 3600
            state = "pre" if el < 0 else "live" if el < GAME_H else "done"
            frac = 1.0 if el < 0 else max(0.0, 1 - el / GAME_H) if el < GAME_H else 0.0
        n_pre += state == "pre"; n_live += state == "live"
        left = proj * frac
        have += pts; rem += left; var += (p_sd(n, proj) ** 2 * frac) if n and proj > 0 else 0
        rows.append({"pid": pid, "player": n or f"#{pid}", "pos": P[n]["pos"] if n else "", "nfl": nfl or "", "pts": round(pts, 1), "proj": r1(proj), "left": r1(left), "state": state, "kick": k_,
                     "slot": sid, "game": gdet, "opp": (g_ or {}).get("opp")})
    return {"pts": round(d_.get("pts") or have, 1), "left": r1(rem), "var": var, "rows": rows, "pre": n_pre, "live": n_live}

_LIVEW = None
def live_week():
    """Teams whose week has started: (points so far + projected rest, spread). Finished weeks have no spread."""
    global _LIVEW
    if _LIVEW is None:
        _LIVEW = {}
        try:
            for t_ in IDS:
                if str(t_) not in LV:
                    continue
                d_ = side_live(t_)
                if any(r_["state"] != "pre" for r_ in d_["rows"]):
                    _LIVEW[t_] = (d_["pts"] + d_["left"], SD_K * math.sqrt(d_["var"]))
        except Exception as ex_:
            print("live week for sims skipped", ex_)
    return _LIVEW


def run(rost, N):
    sc = scen(rost)
    T = len(IDS)
    S = {}
    for w in WKS:
        arr = np.empty((N, T))
        for t in IDS:
            L = sc[t][w]
            pr = np.array([x[0] for x in L]); pr = pr / pr.sum()
            mu = np.array([x[1] for x in L])
            arr[:, IX[t]] = mu[rng.choice(len(L), N, p=pr)] if len(L) > 1 else mu[0] 
            arr[:, IX[t]] -= LEAK.get(t, 0.0)   # this manager's usual lineup mistakes
        sdv = np.array([team_sd(rost[t], w) for t in IDS])
        if w == CUR:   # games already played this week count for real
            for t, (mu_, sd_) in live_week().items():
                arr[:, IX[t]] = mu_; sdv[IX[t]] = sd_
        S[w] = arr + sdv[None, :] * rng.standard_normal((N, T))
    wins = np.tile(W0, (N, 1)); pf = np.tile(PF0, (N, 1))
    wkwin = np.zeros(T)
    for wk, h, a in REM:
        sh, sa = S[wk][:, IX[h]], S[wk][:, IX[a]]
        hw = sh > sa
        wins[:, IX[h]] += hw; wins[:, IX[a]] += ~hw
        pf[:, IX[h]] += sh; pf[:, IX[a]] += sa
        if wk == CUR:
            wkwin[IX[h]] += hw.mean(); wkwin[IX[a]] += (~hw).mean()
    seeds = np.argsort(-(wins * 100000 + pf), axis=1, kind="stable")
    r = np.arange(N)
    g = lambda w, x: S[w][r, x]
    NP = 4 if SET.get("playoff_teams") == 4 else 6
    s = [seeds[:, i] for i in range(NP)]
    pick = lambda w, a, b: (np.where(g(w, a) > g(w, b), a, b), np.where(g(w, a) > g(w, b), b, a))
    if NP == 6:   # top 2 seeds get a bye, then semis, then final
        w36, _ = pick(PO1, s[2], s[5]); w45, _ = pick(PO1, s[3], s[4])
        f1, l1 = pick(PO2, s[0], w45); f2, l2 = pick(PO2, s[1], w36)
        ch, ru = pick(PO3, f1, f2); t3, t4 = pick(PO3, l1, l2)
    else:         # 4 teams: semis then final
        f1, l1 = pick(PO1, s[0], s[3]); f2, l2 = pick(PO1, s[1], s[2])
        ch, ru = pick(PO2, f1, f2); t3, t4 = pick(PO2, l1, l2)
    # who I meet in the semis and final, and how often I win those games
    me_i = IX[ME]
    semis = [(s[0], w45 if NP == 6 else s[3], SEMI), (s[1], w36 if NP == 6 else s[2], SEMI)]
    BR = {"semis": {}, "final": {}}
    def _tally(key, a, b, w):
        for x_, y_ in ((a, b), (b, a)):
            m_ = x_ == me_i
            if m_.any():
                opp_ = y_[m_]; won = g(w, x_)[m_] > g(w, y_)[m_]
                for o in np.unique(opp_):
                    k_ = opp_ == o; d_ = BR[key].setdefault(int(o), [0, 0]); d_[0] += int(k_.sum()); d_[1] += int(won[k_].sum())
    for a, b, w in semis:
        _tally("semis", a, b, w)
    _tally("final", f1, f2, FINAL)
    cnt = lambda x: np.bincount(x.ravel(), minlength=T) / N * 100
    po = cnt(seeds[:, :NP]); bye = cnt(seeds[:, :2]) if NP == 6 else np.zeros(T); s1 = cnt(seeds[:, 0])
    out = {}
    for t in IDS:
        i = IX[t]
        out[t] = {"po": po[i], "bye": bye[i], "s1": s1[i], "ch": cnt(ch)[i], "fi": cnt(ch)[i] + cnt(ru)[i],
                  "p3": cnt(t3)[i], "wk": wkwin[i] * 100,
                  "means": {w: float(sum(p_ * m_ for p_, m_ in sc[t][w]) / sum(p_ for p_, _ in sc[t][w])) - LEAK.get(t, 0.0) for w in WKS}}
    out["_bracket"] = {k: {IDS[o]: {"pct": 100 * c_[0] / N, "win": 100 * c_[1] / max(1, c_[0])} for o, c_ in v.items()} for k, v in BR.items()}
    return out


def r1(x):
    return round(float(x), 1)


t0 = time.time()
base = run(ROSTER, A["sims"]["base"])
mine = base[ME]
print(f"base sims done {time.time() - t0:.1f}s, title {mine['ch']:.1f}%")

# which playoff weeks matter for me: if I'm likely on a bye, the semis + final
PW = ([PO1, PO2] if SET.get("playoff_teams") == 4 else [PO2, PO3] if mine["bye"] >= 50 else [PO1, PO2, PO3])
REGW = [w for w in WKS if CUR < w <= REG]
ros = lambda n: sum(ev(n, w) for w in WKS if w > CUR)
ros_pg = lambda n: ros(n) / max(1, sum(1 for w in WKS if w > CUR and opp(P[n], w)))   # per game he plays (byes don't count)
po_pts = lambda n: sum(ev(n, w) for w in (SEMI, FINAL))
reg_pts = lambda n: sum(ev(n, w) for w in REGW)
team_score = lambda rost, t, ws: sum(lineup(rost[t], w) for w in ws)
my_score = lambda rost: team_score(rost, ME, REGW) + WGT["playoff_week_weight"] * team_score(rost, ME, PW)
MY_BASE = my_score(ROSTER)
status = {t: ("contender" if base[t]["po"] >= 90 else "bubble" if base[t]["po"] >= 8 else "out") for t in IDS}
clone = lambda r: {k: list(v) for k, v in r.items()}

# ---------------- trade value (points over a replacement-level starter) ----------------
REPL_N = {"QB": 13, "RB": 30, "WR": 34, "TE": 13}
ROSW = [w for w in WKS if w > CUR]
ppg_ros = lambda n: sum(ev(n, w) for w in ROSW) / max(1, len(ROSW))
ppg_po = lambda n: sum(ev(n, w) for w in PW) / max(1, len(PW))
REPL = {}
for pos, k in REPL_N.items():
    L = sorted((ppg_ros(n) for n, p in P.items() if p["pos"] == pos), reverse=True)
    L2 = sorted((ppg_po(n) for n, p in P.items() if p["pos"] == pos), reverse=True)
    REPL[pos] = (L[min(k, len(L) - 1)] if L else 0, L2[min(k, len(L2) - 1)] if L2 else 0)
# market value = how the rest of the league sees a guy: season ppg + last 4 games, times how much of the rest of the season he'll play
def avail(n):  # share of his remaining games he's expected to play (bye weeks don't count against him)
    gw = [w for w in ROSW if opp(P[n], w)]
    return sum(V[n]["q"][w] for w in gw) / max(1, len(gw))
def pub(n):
    """What other managers think he's worth: mostly ESPN's rest-of-season number (what they see in the app),
    plus season average and recent form, scaled by how often managers actually start him."""
    p = P[n]; av_ = AVG.get(n, p["avg"]); rec = V[n]["recent"] if V[n]["recent"] is not None else av_
    gl_ = games_left(p, 17)
    er = p["espn_ros"] / gl_ if p.get("espn_ros") and gl_ else None
    if er is not None and av_ > 0 and not (0.35 * av_ <= er <= 2.5 * av_):
        er = None
    base_ = OVR.get(n, (0.5 * er + 0.35 * av_ + 0.15 * rec) if er is not None else (0.7 * av_ + 0.3 * rec))
    st = p.get("start_pct")
    perceive = 0.75 + 0.5 * (st / 100) if st is not None else 1.0
    return base_ * perceive * avail(n)
REPL_PUB = {}
for pos, k in REPL_N.items():
    L = sorted((pub(n) for n, p in P.items() if p["pos"] == pos), reverse=True)
    REPL_PUB[pos] = L[min(k, len(L) - 1)] if L else 0
MKT_OWN = {n: max(0.0, pub(n) - REPL_PUB[p["pos"]]) for n, p in P.items() if p["pos"] in SKILL}
# Market value = FantasyCalc (prices from millions of real trades) when we have it, our own estimate otherwise.
_fcp = ROOT / "data" / LID / "fantasycalc.json"
FC = json.loads(_fcp.read_text()) if _fcp.exists() else {}
FCV = {}
for n, p in P.items():
    x = FC.get(str(p.get("id")))
    if x and x.get("v") and p["pos"] in SKILL:
        v_ = float(x["v"])
        if p["pos"] == "QB" and SET.get("pass_td", 4) >= 6:
            v_ *= 1.15   # FantasyCalc assumes 4-pt passing TDs; QBs are worth more here
        FCV[n] = v_
if len(FCV) >= 60:
    # put our own estimate on the same scale for guys FantasyCalc doesn't list (deep bench / waiver types)
    pairs = sorted((MKT_OWN[n], FCV[n]) for n in FCV if MKT_OWN.get(n, 0) > 0)
    k_ = (sum(b for _, b in pairs) / max(1e-9, sum(a for a, _ in pairs))) if pairs else 1.0
    floor_ = min(FCV.values())
    MKT = {n: (FCV[n] if n in FCV else min(MKT_OWN[n] * k_, floor_ * 0.9)) for n in MKT_OWN}
    MKT_SRC = "FantasyCalc"
else:
    MKT, MKT_SRC = MKT_OWN, "own estimate"
print(f"market values: {MKT_SRC} ({len(FCV)} matched)")
MV, MYV = {}, {}
for n, p in P.items():
    if p["pos"] not in SKILL:
        continue
    ra, rp = REPL[p["pos"]]
    trend = (PROF.get(n) or {}).get("trend") or 1
    MV[n] = max(0.0, ppg_ros(n) - ra) * max(0.9, min(1.1, trend))          # what the league should value him at
    MYV[n] = max(0.0, 0.4 * (sum(ev(n, w) for w in REGW) / max(1, len(REGW)) - ra) + 0.6 * (ppg_po(n) - rp))  # what he's worth to a team on a bye
_mk, _my = max(MKT.values() or [1]) or 1, max(MYV.values() or [1]) or 1
for n in MV:
    PROF.setdefault(n, {})
    PROF[n]["value"] = round(100 * MKT[n] / _mk)
    PROF[n]["my_value"] = round(100 * MYV[n] / _my)
mval = lambda n: MKT.get(n, 0) + 0.3  # tiny floor so bench guys aren't worth exactly zero

# ---------------- rarity tiers: rank at his position by healthy per-game value (injuries don't drop a tier) ----------------
TIER_CUTS = {"QB": (2, 5, 10, 18), "TE": (2, 5, 10, 18), "RB": (3, 8, 18, 36), "WR": (3, 8, 20, 40), "D": (1, 3, 6, 12), "K": (1, 3, 6, 12)}
TIERS = {}
for pos, cuts in TIER_CUTS.items():
    talent = lambda n: max(V[n]["base"], P[n]["avg"] if len([x for x in P[n]["wk"].values() if x]) >= 4 else 0)
    L = sorted([n for n, p in P.items() if p["pos"] == pos], key=lambda n: -talent(n))
    for i, n in enumerate(L):
        TIERS[n] = "legendary" if i < cuts[0] else "epic" if i < cuts[1] else "rare" if i < cuts[2] else "uncommon" if i < cuts[3] else "common"
for n in PROF:
    PROF[n]["tier"] = TIERS.get(n)

# positions where you only ever roster one (no backup TE / D / K), from assumptions.json
ONE_ONLY = set((A.get("waiver_rules") or {}).get("one_only", ["TE", "D", "K"]))

# ---------------- trade search ----------------
# ---------------- each manager's habits from this season's transactions (offers, accepts, declines, pickups) ----------------
MGR = {}
_tp = ROOT / "data" / LID / "transactions.json"
if _tp.exists():
    _tx = json.loads(_tp.read_text())
    for t in IDS:
        MGR[t] = {"acc": 0, "dec": 0, "offers": 0, "moves": 0, "last": 0}
    for x in _tx:
        tm, ty, st, dt = x.get("team"), x.get("type"), x.get("status"), x.get("date") or 0
        if tm not in MGR:
            continue
        g = MGR[tm]
        if ty == "TRADE_ACCEPT":
            g["acc"] += 1
        elif ty == "TRADE_DECLINE":
            g["dec"] += 1
        elif ty == "TRADE_PROPOSAL":
            g["offers"] += 1
        elif ty in ("FREEAGENT", "WAIVER") and st == "EXECUTED":
            g["moves"] += 1
        if ty in ("FREEAGENT", "WAIVER", "TRADE_PROPOSAL", "TRADE_ACCEPT", "TRADE_DECLINE") and st not in ("FAILED_INVALIDPLAYERSOURCE",):
            g["last"] = max(g["last"], dt)
    _la, _ld = sum(g["acc"] for g in MGR.values()), sum(g["dec"] for g in MGR.values())
    LG_ACC = (_la + 1) / (_la + _ld + 2)
    for t, g in MGR.items():
        g["acc_rate"] = (g["acc"] + 6 * LG_ACC) / (g["acc"] + g["dec"] + 6)   # shrunk toward the league's overall yes-rate
        g["days_idle"] = round((time.time() * 1000 - g["last"]) / 864e5, 1) if g["last"] else 99
        lo = lambda p_: math.log(p_ / (1 - p_))
        g["adj"] = lo(g["acc_rate"]) - lo(LG_ACC) - (1.5 if g["days_idle"] > 21 else 0.7 if g["days_idle"] > 10 else 0)
    print("manager habits:", {TNAME[t][:12]: (g["acc"], g["dec"], g["days_idle"]) for t, g in list(MGR.items())[:6]})

THEIR_START = {t: {x["player"] for x in lineup(ROSTER[t], next(iter(REGW), SEMI), detail=True)[1]} for t in IDS}
cands = []
mine_pool = [n for n in ROSTER[ME] if n not in CORE and P[n]["pos"] in SKILL and ros(n) > 6]
for t in IDS:
    if t == ME:
        continue
    theirs = sorted([n for n in ROSTER[t] if P[n]["pos"] in SKILL and ros(n) > 15], key=lambda n: -ros(n))[:13]
    gives = [[a] for a in mine_pool] + [list(c) for c in itertools.combinations(mine_pool, 2)]
    gets = [[a] for a in theirs] + [list(c) for c in itertools.combinations(theirs, 2)]
    base_t = team_score(ROSTER, t, REGW)
    for G in gives:
        for T_ in gets:
            if (len(G) == 2 and min(PROF[x].get("value", 0) for x in G) < 1) or (len(T_) == 2 and min(PROF[x].get("value", 0) for x in T_) < 5):
                continue  # no pointless throw-ins
            r = clone(ROSTER)
            for n in G: r[ME].remove(n); r[t].append(n)
            for n in T_: r[t].remove(n); r[ME].append(n)
            if any(sum(1 for x in r[ME] if P[x]["pos"] == pos_ and x not in AVAIL) > 1 for pos_ in ONE_ONLY if any(P[x]["pos"] == pos_ for x in T_)):
                continue   # would leave me holding a backup TE / D / K
            gain = my_score(r) - MY_BASE
            if gain < (3 if len(G) + len(T_) == 4 else 1.5):
                continue
            # value check uses market value (what other managers see), with a 25% tax on the side sending 2 players
            # what they get vs what they give, in market value. The side getting the best player in a
            # 2-for-1 pays an ~8% "stud premium" (PFF's redraft rule), instead of a flat tax.
            vin, vout = sum(mval(n) for n in G), sum(mval(n) for n in T_)
            if len(G) != len(T_):
                stud = max(G + T_, key=mval)
                if stud in G and len(G) < len(T_): vin += 0.08 * mval(stud)
                if stud in T_ and len(T_) < len(G): vout += 0.08 * mval(stud)
            ratio = vin / max(vout, 0.5)
            best_g, best_t = max(mval(n) for n in G), max(mval(n) for n in T_)
            need = (team_score(r, t, REGW) - base_t) / max(1, len(REGW)) if REGW else 0
            # nobody gives you two good players for one unless your guy is clearly the best player in the deal
            two_for_one_ok = len(T_) < 2 or best_g >= 1.15 * best_t
            both_start = len(T_) == 2 and all(x in THEIR_START[t] for x in T_)
            if both_start and need < -8:
                continue   # nobody hands over two starters and gets way worse
            st_g = max((P[x].get("start_pct") or 0) for x in G); st_t = max((P[x].get("start_pct") or 0) for x in T_)
            start_ok = st_g >= st_t - 25   # nobody gives up a guy they start every week for a guy the whole league benches
            soon = [w for w in WKS if CUR < w <= CUR + 3] or [CUR]
            healthy_now = all(sum(V[x]["q"][w] for w in soon) / len(soon) >= 0.6 and V[x]["q"].get(CUR, 1) >= 0.5 for x in G)   # and he has to be able to play THIS week: managers who need to win now won't take a guy who's out   # a team still playing for something needs guys who play now
            win_now_ok = healthy_now   # every manager plays to win this week, even 2-8 teams: nobody takes a hurt guy
            real = two_for_one_ok and start_ok and win_now_ok and not (both_start and need < -3) and (ratio >= 1.15 if status[t] == "out" else (ratio >= 0.95 and need >= -1))   # within 5% = fair; eliminated teams want a clear win
            stretch = (len(T_) < 2 or best_g >= best_t) and ratio >= 0.85 and need >= -6 and st_g >= st_t - 45 and win_now_ok
            if not real and not stretch:
                continue
            # rough chance they say yes: how much market value they gain, and (if they're still alive) whether their lineup gets better
            # start from how often offers in THIS league get accepted, then: value they gain, their lineup, their own history
            base_lo = math.log(LG_ACC / (1 - LG_ACC)) if MGR else math.log(0.3 / 0.7)
            lg_ = base_lo + 2.5 * max(-1, min(1, math.log(max(ratio, 0.05)))) + (0 if healthy_now else -2.0) + (0 if start_ok else -0.8)
            if status[t] != "out":
                lg_ += 0.3 * max(-6, min(4, need))
            lg_ += (MGR.get(t) or {}).get("adj", 0)   # this manager's own yes-rate and how active he is
            acc = max(3, min(90, 100 / (1 + math.exp(-lg_))))
            cands.append({"t": t, "G": G, "T": T_, "gain": gain, "ratio": ratio, "need": need, "real": real, "r": r, "acc": acc})
cands.sort(key=lambda c: -c["gain"])
seen, top, nr, ns = set(), [], 0, 0
quota = A["sims"]["trades_to_sim"]
for c in cands:
    k = ("+".join(c["T"]), c["real"])
    core_t = max(c["T"], key=mval); core_g = max(c["G"], key=mval)
    if k in seen or (c["real"] and nr >= quota * 2 // 3) or (not c["real"] and ns >= quota // 3) or sum(1 for x in top if x["T"] == c["T"]) >= 1 \
       or sum(1 for x in top if max(x["T"], key=mval) == core_t) >= 2 or sum(1 for x in top if x["t"] == c["t"] and max(x["G"], key=mval) == core_g) >= 2:   # variety: not 7 versions of the same deal
        continue
    seen.add(k); top.append(c)
    if c["real"]: nr += 1
    else: ns += 1

# ---------------- the story behind each trade: why them, why me, and a message I can send ----------------
SLOTNAME = {"QB": "QB", "RB": "RB", "WR": "WR", "TE": "TE", "FLEX": "FLEX", "RB/WR/TE": "FLEX", "OP": "SUPERFLEX", "D/ST": "D", "K": "K"}
def nice_slot(s):
    return SLOTNAME.get(s, s)
def first(n):
    """Short name for chat: last name, skipping Jr./III, team name for defenses."""
    if n.endswith("D/ST"):
        return n.split(" ")[0]
    parts = [x for x in n.split(" ") if x.rstrip(".") not in ("Jr", "Sr", "II", "III", "IV", "V")]
    return parts[-1] if len(parts) > 1 else n
def poss(n):
    return n + ("'" if n.endswith("s") else "'s")
def took_spot(n, leaving, starting=None):
    """The guy at the same position he replaces in the trade, if any (and only if that guy was actually starting)."""
    return next((x for x in leaving if P[x]["pos"] == P[n]["pos"] and (starting is None or x in starting)), None)
def slot_swap(before_lu, after_lu, new_players, leaving=()):
    """For a lineup before/after a trade: which new guy starts, in what slot, and who he pushes out (or whose spot he takes over)."""
    out = []
    aset = {x["player"]: x for x in after_lu}
    pushed = [x for x in before_lu if x["player"] not in aset and x["player"] not in leaving]
    for n in new_players:
        if n in aset:
            same = [x for x in pushed if P[x["player"]]["pos"] == P[n]["pos"]]   # only call it a swap when it's the same position
            rep = min(same, key=lambda x: x["pts"]) if same else None
            if rep: pushed.remove(rep)
            out.append((n, nice_slot(aset[n]["slot"]), aset[n]["pts"], rep))
    return out
def depth(t, pos, w):
    """How many guys at a position on a team would score at least a starter-ish number."""
    bar = {"QB": 14, "RB": 9, "WR": 9, "TE": 7}.get(pos, 99)
    return sum(1 for n in ROSTER[t] if P[n]["pos"] == pos and ev(n, w) >= bar)
def trade_story(c):
    t, G, T_ = c["t"], c["G"], c["T"]
    w = next((x for x in REGW), CUR) if status[t] != "out" else SEMI
    tb, tlu_b = lineup(ROSTER[t], w, detail=True)
    ta, tlu_a = lineup(c["r"][t], w, detail=True)
    rec = f'{TEAMS[t]["w"]}-{TEAMS[t]["l"]}'
    po = base[t]["po"]
    their_starting = {x["player"] for x in tlu_b}
    # what they get out of it
    fills = slot_swap(tlu_b, tlu_a, G, T_)
    skill_b = [x for x in tlu_b if P[x["player"]]["pos"] in SKILL and x["player"] not in T_]
    weak = min(skill_b, key=lambda x: x["pts"]) if skill_b else None
    sit = ("they're " + rec + " and fighting for a playoff spot (" + f"{po:.0f}%" + " to make it), so they need points now") if status[t] == "bubble" else \
          ("they're " + rec + " and basically locked into the playoffs, so they're building for a title run") if status[t] == "contender" else \
          ("they're " + rec + " and almost out of it, so they should care about value more than wins")
    why_them = [sit[0].upper() + sit[1:] + "."]
    if fills:
        n, sl, pts, rep = fills[0]
        why_them.append(f"{n} would start at {sl} for them" + (f" over {rep['player']} ({rep['pts']:.1f} pts)" if rep else f" in {poss(first(took_spot(n, T_, their_starting)))} spot" if took_spot(n, T_, their_starting) else "") + f", about {pts:.1f} pts a week.")
    elif weak:
        why_them.append(f"Their weakest starter is {weak['player']} at {nice_slot(weak['slot'])} ({weak['pts']:.1f} pts).")
    spare = []
    for n in T_:
        pos = P[n]["pos"]
        if n not in their_starting:
            spare.append(f"{n} is on their bench right now")
        elif depth(t, pos, w) - sum(1 for x in tlu_b if P[x["player"]]["pos"] == pos) >= 1:
            spare.append(f"they're deep at {pos} ({depth(t, pos, w)} startable guys), so {first(n)} is easier to give up")
    if spare:
        why_them.append(spare[0][0].upper() + spare[0][1:] + ".")
    d = c["need"]
    if abs(d) >= 0.5:
        why_them.append(f"Their lineup goes {'up' if d > 0 else 'down'} about {abs(d):.1f} pts a week.")
    # what I get out of it
    my_w = PW[-1]
    _, mlu_b = lineup(ROSTER[ME], my_w, detail=True)
    _, mlu_a = lineup(c["r"][ME], my_w, detail=True)
    mine_fills = slot_swap(mlu_b, mlu_a, T_, G)
    po_gain = sum(lineup(c["r"][ME], x) - lineup(ROSTER[ME], x) for x in PW)
    why_me = []
    for n, sl, pts, rep in mine_fills[:2]:
        why_me.append(f"{n} starts at {sl} for you in the playoffs ({pts:.1f} pts)" + (f" over {rep['player']} ({rep['pts']:.1f})." if rep else f" in {poss(first(took_spot(n, G)))} spot." if took_spot(n, G) else "."))
    lost = [n for n in G if n in {x["player"] for x in mlu_b}]
    if lost:
        why_me.append(f"You lose {', '.join(lost)} from your playoff lineup, but it nets out to {po_gain:+.1f} pts across the playoff weeks.")
    else:
        why_me.append(f"{' and '.join(G)} {'is' if len(G) == 1 else 'are'} not starting for you in the playoffs anyway, so it's +{po_gain:.1f} pts across the playoff weeks.")
    # a message to send them
    gnames = " and ".join(G); tnames = " and ".join(T_)
    best_g = max(G, key=lambda n: mval(n)); best_t = max(T_, key=lambda n: mval(n))
    reasons = []
    if d >= 0.5:
        reasons.append(f"it bumps your lineup about {d:.1f} pts a week" + (" for the playoff push" if status[t] == "bubble" else ""))
    if fills:
        n, sl, pts, rep = fills[0]
        reasons.append(f"{first(n)} slides right into your {sl} spot" + (f" over {first(rep['player'])}" if rep else ""))
    if len(T_) > len(G):
        reasons.append(f"you turn two guys into the best player in the deal and open a roster spot for a waiver pickup" if mval(best_g) >= mval(best_t) else "you open a roster spot for a waiver pickup")
    elif len(G) > len(T_):
        reasons.append(f"you get depth for injuries and byes down the stretch")
    for n in T_:
        if n not in their_starting:
            reasons.append(f"{first(n)} is just sitting on your bench"); break
    if not reasons and mval(best_g) > mval(best_t):
        reasons.append(f"you're getting the best player in the deal")
    if len(reasons) < 2:
        for n in T_:
            pos = P[n]["pos"]
            if n in their_starting and depth(t, pos, w) - sum(1 for x in tlu_b if P[x["player"]]["pos"] == pos) >= 1:
                reasons.append(f"you're deep at {pos} so you can cover {poss(first(n))} spot"); break
    if status[t] == "out" and not reasons:
        reasons.append("you're probably not making the playoffs, so you might as well get the better long-term guy")
    if c["ratio"] >= 1.35:
        why_me.append(f"You're overpaying in trade value ({c['ratio']:.2f}x what you get back). It still helps your title odds, but try asking for a little more first.")
    pitch = f"Would you do {gnames} for {tnames}? " + (("I think " + reasons[0] + (", and " + reasons[1] if len(reasons) > 1 else "") + ".") if reasons else "Let me know if you'd want to tweak it.")
    mg = MGR.get(t)
    if mg:
        why_them.append(f"They've accepted {mg['acc']} of {mg['acc'] + mg['dec']} trade offers this season" + (f" and haven't made a move in {round(mg['days_idle'])} days" if mg["days_idle"] > 10 else f" and were active {round(mg['days_idle'])} days ago") + ".")
    if d < -0.5 and not c["real"]:
        why_them.append("Heads up: on paper this makes their lineup worse, so expect them to counter or say no.")
    elif d < -0.5:
        why_them.append("Their lineup dips a little, but they get fair value back, so it's a reasonable ask.")
    return {"why_them": why_them, "why_me": why_me, "pitch": pitch}

trades = []
for c in top:
    res_full = run(c["r"], A["sims"]["per_trade"]); res = res_full[ME]
    trades.append({"partner": TNAME[c["t"]], "partner_id": c["t"], "partner_status": status[c["t"]], "give": " + ".join(c["G"]),
                   "get": " + ".join(c["T"]), "title_pct": r1(res["ch"]), "change_pts": r1(res["ch"] - mine["ch"]), "final_pct": r1(res["fi"]),
                   "value_ratio": round(c["ratio"], 2), "partner_weekly_gain": r1(c["need"]), "accept_pct": round(c["acc"]), "mgr": ({"acc": MGR[c["t"]]["acc"], "dec": MGR[c["t"]]["dec"], "idle": MGR[c["t"]]["days_idle"], "offers": MGR[c["t"]]["offers"]} if c["t"] in MGR else None), "kind": "realistic" if c["real"] else "stretch",
                   "blocked": c["t"] in NO_TRADE, "wk16": r1(res["means"][SEMI]), "wk17": r1(res["means"][FINAL]), "wk16_before": r1(mine["means"][SEMI]), "wk17_before": r1(mine["means"][FINAL]),
                   # the "why" breakdown
                   "weeks": [{"w": w, "before": r1(mine["means"][w]), "after": r1(res["means"][w]), "po": w in PW} for w in REGW + [w for w in PLW if w not in REGW]],
                   "their_before": r1(team_score(ROSTER, c["t"], REGW) / max(1, len(REGW))), "their_after": r1(team_score(c["r"], c["t"], REGW) / max(1, len(REGW))),
                   "their_po_pct": r1(base[c["t"]]["po"]), "their_title_after": r1(res_all[c["t"]]["ch"]) if (res_all := res_full) else None,
                   "mv_send": r1(sum(MKT.get(n, 0) for n in c["G"])), "mv_get": r1(sum(MKT.get(n, 0) for n in c["T"])), **trade_story(c)})
trades = [x for x in trades if x["change_pts"] >= 1.0]   # anything smaller is noise, not worth a trade
trades.sort(key=lambda x: (x["kind"] != "realistic", -(x["accept_pct"] * 0.6 + min(x["change_pts"], 10) * 4)))   # most likely to get accepted first, still rewarding bigger gains
if SET.get("trade_deadline") and SET["trade_deadline"] / 1000 < time.time():
    trades = []   # deadline passed: trades are locked, so stop suggesting them
print(f"trades: {len(cands)} candidates, {len(trades)} simmed, {time.time() - t0:.1f}s")

# ---------------- waivers ----------------
fa = [n for n, p in P.items() if p["t"] == 0 and p["pos"] in SKILL + ("D", "K")]
BACK = {n for n, a in AVAIL.items() if sum(float(a.get(str(w), 0)) for w in PLW) / max(1, len(PLW)) >= 0.4}   # hurt but expected back for the playoffs
bench = sorted([n for n in ROSTER[ME] if n not in CORE and n not in BACK and (P[n].get("own") or 0) < 60], key=lambda n: ros(n) + po_pts(n))   # don't drop hurt guys we expect back, or names the league still values (trade those instead)
# ---------------- fill-ins: a backup QB/TE/D/K is OK only while the main guy is on bye or hurt ----------------
# The one on bye or out is the main guy (protected, never suggested as a drop). The other is a fill-in to cut once he's back.
FILL_POS = set(ONE_ONLY) | {"QB"}
def sits_now(x):
    return opp(P[x], CUR) is None or (P[x].get("inj") or "ACTIVE") in ("OUT", "INJURY_RESERVE", "DOUBTFUL", "SUSPENSION")
PROTECT, FILL_TODO = set(), []
try:
    _fp = ROOT / "data" / LID / "fillins.json"
    FI_ = json.loads(_fp.read_text()) if _fp.exists() else {}
    for pos_ in FILL_POS:
        mine_ = [x for x in ROSTER[ME] if P[x]["pos"] == pos_]
        if len(mine_) < 2:
            FI_.pop(pos_, None)
            continue
        out_ = [x for x in mine_ if sits_now(x)]; in_ = [x for x in mine_ if not sits_now(x)]
        if out_ and in_:
            main_ = max(out_, key=lambda x: ros(x) + po_pts(x)); fill_ = max(in_, key=lambda x: ev(x, CUR))
            PROTECT.add(main_)
            if pos_ not in FI_ or FI_[pos_].get("main") != main_:
                FI_[pos_] = {"main": main_, "fill": fill_, "wk": CUR}
        elif not out_ and pos_ in FI_ and FI_[pos_]["main"] in mine_ and FI_[pos_]["fill"] in mine_ and FI_[pos_]["wk"] < CUR:
            m_, f_ = FI_[pos_]["main"], FI_[pos_]["fill"]
            PROTECT.add(m_)
            FILL_TODO.append({"urgent": False, "icon": "✂️", "title": f"{m_} is back: drop {f_}", "detail": f"{f_} was your fill-in while {m_} sat. You only need one {('D/ST' if pos_ == 'D' else pos_)}, so free up the spot.", "tab": "waivers"})
        if FI_.get(pos_) and (FI_[pos_].get("main") not in mine_ or FI_[pos_].get("fill") not in mine_) and not (out_ and in_):
            FI_.pop(pos_, None)   # stale: one of them isn't on the roster anymore
        if pos_ in ONE_ONLY and not out_ and len(in_) >= 2 and not any(pos_ in (t_.get("pos") or "") or any(x in t_["title"] for x in mine_) for t_ in FILL_TODO):
            keep_ = max(in_, key=lambda x: ros(x) + po_pts(x)); cut_ = min(in_, key=lambda x: ros(x) + po_pts(x))
            if keep_ != cut_ and cut_ not in BACK:
                FILL_TODO.append({"urgent": False, "icon": "✂️", "title": f"Two healthy {('D/STs' if pos_ == 'D' else pos_ + 's')}: drop {cut_}", "detail": f"Keep {keep_} (more points rest of season and playoffs). You only need one, so use the spot on a bench bat.", "tab": "waivers", "pos": pos_})
    _fp.write_text(json.dumps(FI_, separators=(",", ":")))
    if PROTECT:
        print("fill-in rule protects:", sorted(PROTECT))
except Exception as ex_:
    print("fill-ins skipped", ex_)
bench = [x for x in bench if x not in PROTECT]
waivers = []
for n in fa:
    pos = P[n]["pos"]
    if pos in ONE_ONLY:   # never roster a backup TE/D/K: only a straight swap for the one you have
        all_ = [x for x in ROSTER[ME] if P[x]["pos"] == pos]
        same = sorted([x for x in all_ if x not in CORE and x not in PROTECT and x not in BACK and not sits_now(x)], key=ros)
        fill_for = None
        if not same:
            hurt_ = [x for x in all_ if x in BACK or sits_now(x)]
            if not hurt_ or not all_ or len(hurt_) < len(all_) or not bench:
                continue
            fill_for = max(hurt_, key=lambda x: ros(x) + po_pts(x))   # our only one is out but coming back: pick up a fill-in, keep him
            drop = next((x for x in bench if P[x]["pos"] not in ONE_ONLY), None)
            if not drop:
                continue
        else:
            drop = same[0]
    else:
        if not bench:
            continue
        drop = next((x for x in bench if P[x]["pos"] == pos and ros(x) < ros(n)), bench[0])
        if P[drop]["pos"] in ONE_ONLY and sum(1 for x in ROSTER[ME] if P[x]["pos"] == P[drop]["pos"]) <= 1:
            drop = next((x for x in bench if P[x]["pos"] not in ONE_ONLY), drop)
    r = clone(ROSTER); r[ME].remove(drop); r[ME].append(n)
    waivers.append({"player": n, "pos": pos, "nfl": P[n]["nfl"], "drop": drop, "ros_gain": r1(my_score(r) - MY_BASE),
                    "this_week_gain": r1(lineup(r[ME], CUR) - lineup(ROSTER[ME], CUR)), "ros_ppg": r1(ros_pg(n)),
                    "playoff_pts": r1(po_pts(n)), "opp16": opp(P[n], SEMI) or "BYE", "opp17": opp(P[n], FINAL) or "BYE", "own_pct": P[n]["own"], "_r": r,
                    "fill_for": fill_for if pos in ONE_ONLY else None})
waivers = [x for x in waivers if x["ros_gain"] > 0 or (x["this_week_gain"] > 0 and x["ros_gain"] > -3)]
waivers.sort(key=lambda x: -(x["ros_gain"] + 2 * x["this_week_gain"]))
waivers = waivers[:12]
# ---------------- playoff streaming plan: best D/ST and K for each of my playoff weeks (free agents + mine), never a backup ----------------
stream_plan = {}
try:
    for pos_ in ("D", "K", "TE"):
        mine_ = [n for n in ROSTER[ME] if P[n]["pos"] == pos_]
        pool_ = [n for n, p in P.items() if p["pos"] == pos_ and (p["t"] == 0 or n in mine_)]
        weeks_ = []
        for w_ in PLW:
            ranked = sorted(pool_, key=lambda n: -(V[n]["v"].get(w_, 0) * V[n]["q"].get(w_, 1)))[:3]
            weeks_.append({"week": w_, "label": "Semis" if w_ == SEMI else "Final" if w_ == FINAL else f"Week {w_}",
                           "options": [{"player": n, "pts": r1(V[n]["v"].get(w_, 0)), "opp": opp(P[n], w_) or "BYE", "mine": n in mine_, "own_pct": P[n].get("own")} for n in ranked],
                           "mine_pts": r1(max([V[n]["v"].get(w_, 0) for n in mine_] or [0]))})
        tips = []
        for wk_ in weeks_:
            best = wk_["options"][0] if wk_["options"] else None
            if best and not best["mine"] and best["pts"] - wk_["mine_pts"] >= 1.5:
                tips.append(f"{wk_['label']} (Week {wk_['week']}): pick up {best['player']} ({best['pts']} vs {best['opp']}) the Tuesday before, dropping your {pos_} for that week. That's +{round(best['pts'] - wk_['mine_pts'], 1)}.")
        stream_plan[pos_] = {"weeks": weeks_, "tips": tips, "mine": mine_}
except Exception as ex_:
    print("stream plan failed", ex_)
# ---------------- playoff stashes: free agents (QB/RB/WR) who'd start for me in the playoff weeks ----------------
try:
    _drop = next((b for b in bench if P[b]["pos"] not in ONE_ONLY), None) or next(iter(sorted(
        [n for n in ROSTER[ME] if P[n]["pos"] not in ONE_ONLY and n not in CORE and n not in BACK and n not in PROTECT], key=lambda n: ros(n) + po_pts(n))), None)
    if _drop and PLW:
        cand_ = sorted([n for n in fa if P[n]["pos"] in ("QB", "RB", "WR")], key=lambda n: -po_pts(n))[:40]
        base_po = {w_: lineup(ROSTER[ME], w_) for w_ in PLW}
        st_ = []
        for n in cand_:
            r_ = [x for x in ROSTER[ME] if x != _drop] + [n]
            gw = {w_: lineup(r_, w_) - base_po[w_] for w_ in PLW}
            g_ = sum(gw.values())
            if g_ >= 3:
                st_.append({"player": n, "pos": P[n]["pos"], "nfl": P[n]["nfl"], "drop": _drop, "gain": r1(g_), "own_pct": P[n].get("own"),
                            "weeks": [{"week": w_, "opp": opp(P[n], w_) or "BYE", "gain": r1(gw[w_])} for w_ in PLW]})
        st_.sort(key=lambda x: -x["gain"])
        stream_plan["stash"] = st_[:5]
except Exception as ex_:
    print("playoff stash failed", ex_)
# ---------------- waiver blocks: free agents your likely playoff opponents need most ----------------
blocks = []
try:
    _br = base.get("_bracket") or {}
    opp_w = {}   # opponent -> (chance I face them in the semis or final, their playoff week)
    for rnd, wk_ in (("semis", SEMI), ("final", FINAL)):
        for o_, v_ in (_br.get(rnd) or {}).items():
            if o_ != ME and wk_ is not None:
                opp_w.setdefault(o_, []).append((v_["pct"] / 100, wk_))
    top_opp = sorted(opp_w, key=lambda o_: -sum(c for c, _ in opp_w[o_]))[:4]
    for n in fa:
        if P[n]["pos"] not in SKILL or P[n]["pos"] in ONE_ONLY:   # no D/K/TE blocks: that would mean a backup at a one-only spot
            continue
        need, who = 0.0, []
        for o_ in top_opp:
            g_ = 0.0
            for c_, w_ in opp_w[o_]:
                g_ += c_ * (lineup(ROSTER[o_] + [n], w_) - lineup(ROSTER[o_], w_))
            if g_ > 0.05:
                need += g_; who.append((TNAME[o_], round(g_, 2)))
        if need >= 0.25:
            mine_g = sum(lineup(ROSTER[ME] + [n], w_) - lineup(ROSTER[ME], w_) for w_ in PLW)
            blocks.append({"player": n, "pos": P[n]["pos"], "nfl": P[n]["nfl"], "block_pts": r1(need), "teams": sorted(who, key=lambda z: -z[1])[:3],
                           "my_gain": r1(mine_g), "own_pct": P[n]["own"]})
    blocks.sort(key=lambda x: -(x["block_pts"] + 0.5 * max(0, x["my_gain"])))
    blocks = blocks[:6]
except Exception as ex_:
    print("blocks failed", ex_); blocks = []
for x in waivers[:6]:
    if x["ros_gain"] > 0:
        x["change_pts"] = r1(run(x["_r"], A["sims"]["per_trade"])[ME]["ch"] - mine["ch"])
for x in waivers:
    x.pop("_r")

# ---------------- what could swing it: my key guys hurt for the playoffs ----------------
swing = []
keyguys = sorted([n for n in ROSTER[ME] if P[n]["pos"] in SKILL], key=lambda n: -po_pts(n))[:4]
for n in keyguys:
    saved = dict(V[n]["q"])
    for w in (PO1, PO2, PO3):
        V[n]["q"][w] = 0.0
    res = run(ROSTER, A["sims"]["per_trade"])[ME]
    V[n]["q"] = saved
    swing.append({"what": f"{n} out for the playoffs", "change_pts": r1(res["ch"] - mine["ch"])})
swing.sort(key=lambda x: x["change_pts"])

# ---------------- rankings ----------------
nw = max(1, len([w for w in WKS if w > CUR]))
ranks = []
for n, p in P.items():
    if p["pos"] not in SKILL + ("D", "K"):
        continue
    o = TNAME.get(p["t"], "Free agent")
    ranks.append({"player": n, "wk_pts": r1(ev(n, CUR)), "opp_now": opp(p, CUR) or "BYE", "pos": p["pos"], "nfl": p["nfl"], "owner": "You" if p["t"] == ME else o, "ros_ppg": r1(ros_pg(n)),
                  "reg_pts": r1(reg_pts(n)), "playoff_pts": r1(po_pts(n)), "opp16": opp(p, SEMI) or "BYE", "rank16": opp_rank(p, SEMI),
                  "opp17": opp(p, FINAL) or "BYE", "rank17": opp_rank(p, FINAL), "recent": V[n]["recent"], "status": p["inj"],
                  "value": PROF.get(n, {}).get("value"), "my_value": PROF.get(n, {}).get("my_value"),
                  "xfp": PROF.get(n, {}).get("xfp"), "fpoe": PROF.get(n, {}).get("fpoe"), "trend": PROF.get(n, {}).get("trend"),
                  "sos_ros": PROF.get(n, {}).get("sos_ros_label"), "sos_po": PROF.get(n, {}).get("sos_po_label"), "own_chg": p.get("own_chg")})
for pos in SKILL + ("D", "K"):
    L = [x for x in ranks if x["pos"] == pos]
    for i, x in enumerate(sorted(L, key=lambda x: -x["wk_pts"])): x["wk_n"] = i + 1
    for i, x in enumerate(sorted(L, key=lambda x: -x["ros_ppg"])): x["ros_n"] = i + 1
    for i, x in enumerate(sorted(L, key=lambda x: -x["playoff_pts"])): x["po_n"] = i + 1
lim = {"QB": 20, "TE": 20, "RB": 45, "WR": 55, "D": 32, "K": 32}
ranks = [x for x in ranks if x["ros_n"] <= lim[x["pos"]] or x["po_n"] <= lim[x["pos"]] or x.get("wk_n", 99) <= lim[x["pos"]] or x["owner"] == "You"]
ranks.sort(key=lambda x: -x["playoff_pts"])


# ---------------- breakout radar: who's about to become a weekly starter? ----------------
# 1) opportunity right now = expected fantasy points from his targets/carries the last 3 games (league scoring)
# 2) + work freed up by a teammate who just got hurt, 3) x efficiency (shrunk toward average) x schedule,
# 4) Monte Carlo: role sticks or fades back + week-to-week noise -> chance he's a weekly starter the rest of the way
OUTS = ("OUT", "INJURY_RESERVE", "SUSPENSION")
GROUP = lambda pos: ("RB",) if pos == "RB" else ("WR", "TE")
def xlist(n):
    e = USAGE.get(norm(n)) or {}
    return [x for x in e.get("weeks", []) if x["w"] < CUR and x.get("xs")]
STARTER_N = {"RB": 24, "WR": 24, "TE": 12}
THR = {}
for pos, k in STARTER_N.items():
    L = sorted((ros_pg(n) for n, p in P.items() if p["pos"] == pos and p.get("inj") not in OUTS), reverse=True)
    THR[pos] = L[k - 1] if len(L) >= k else 8
team_wk = {}
for e in USAGE.values():
    for x in e.get("weeks", []):
        team_wk.setdefault(e.get("team"), set()).add(x["w"])
brk_rng = np.random.default_rng(777)
breakouts = []
for n, p in P.items():
    pos = p["pos"]
    if pos not in STARTER_N or p.get("inj") in OUTS + ("DOUBTFUL",) or n in FILLIN:
        continue
    u = xlist(n)
    if len(u) < 3:
        continue
    e = USAGE.get(norm(n)) or {}
    tw = sorted(w for w in team_wk.get(e.get("team"), ()) if w < CUR)
    if not tw or u[-1]["w"] < tw[-1] - 1:   # hasn't played in his team's last 2 games
        continue
    xl = [league_xpts(x["xs"]) for x in u]; al = [league_pts(x) for x in u]
    now = sum(xl[-3:]) / 3
    before = sum(xl[:-3]) / len(xl[:-3]) if len(xl) >= 5 else sum(xl) / len(xl)
    # teammates who just went down (played in the team's recent games, now out) free up their work
    vac, vac_who = 0.0, []
    recent_team = set(tw[-3:])
    for m, q_ in P.items():
        if m == n or q_["nfl"] != p["nfl"] or q_["pos"] not in GROUP(pos) or q_.get("inj") not in OUTS:
            continue
        um = xlist(m)
        if sum(1 for x in um if x["w"] in recent_team) < 2:
            continue   # already out during his last 3 games, so it's baked into his numbers
        mx = sum(league_xpts(x["xs"]) for x in um[-4:]) / len(um[-4:])
        mates = [k for k, q2 in P.items() if q2["nfl"] == p["nfl"] and q2["pos"] in GROUP(pos) and q2.get("inj") not in OUTS and len(xlist(k)) >= 1]
        pool = sum(sum(league_xpts(x["xs"]) for x in xlist(k)[-3:]) / max(1, len(xlist(k)[-3:])) for k in mates) or 1
        share = min(0.6, now / pool)
        vac += 0.7 * mx * share; vac_who.append(m)
    g = len(xl); ratio = sum(al) / max(1, sum(xl))
    eff = 1 + (ratio - 1) * g / (g + 8)
    ng, pf = e.get("ngs") or {}, e.get("pfr") or {}
    tal = []
    try:
        if pos == "RB" and float(ng.get("ryoe_att") or 0) >= 0.3: eff *= 1.03; tal.append(f"he gains {float(ng['ryoe_att']):+.1f} yards per carry more than his blocking gives him")
        if pos != "RB" and float(ng.get("sep") or 0) >= (3.0 if pos == "TE" else 3.3): eff *= 1.03; tal.append(f"he gets open ({float(ng['sep']):.1f} yards of separation)")
        if pos != "RB" and float(ng.get("yacoe") or 0) >= 1: eff *= 1.02; tal.append("he makes extra yards after the catch")
    except (TypeError, ValueError):
        pass
    eff = max(0.8, min(1.25, eff))
    fw = [opp_factor(p, w) for w in ROSW if opp(p, w)]
    if not fw:
        continue
    sched = sum(fw) / len(fw)
    proj = (now + vac) * eff * sched
    fade = (before + 0.5 * vac) * eff * sched
    grew = all(x > before for x in xl[-3:])
    p_stick = 0.75 if grew or vac > 0 else 0.55
    N = 20000
    stick = brk_rng.random(N) < p_stick
    mu = np.where(stick, proj, 0.5 * (proj + fade)) * np.exp(0.18 * brk_rng.standard_normal(N) - 0.0162)
    games = [w for w in ROSW if opp(p, w)]
    k = 1 / 0.55 ** 2   # gamma shape for ~55% week-to-week swing
    wk = brk_rng.gamma(k, (mu / k)[:, None], (N, len(games)))
    avg = wk.mean(1)
    pw = [i for i, w in enumerate(games) if w in PW]
    p_starter = float((avg >= THR[pos]).mean())
    p_boom = float((wk[:, pw] >= 20).any(1).mean()) if pw else 0.0
    if p["avg"] >= THR[pos] * 0.95 or proj < THR[pos] * 0.7:
        continue   # already a starter, or not close
    why = []
    if now - before >= 1.5:
        why.append(f"His role is growing: his targets and carries are worth {now:.1f} pts a game the last 3 games, up from {before:.1f} before.")
    if vac_who:
        why.append(f"{' and '.join(vac_who)} just went down, which opens up about {vac:.1f} pts a game of work for him.")
    if ratio < 0.9 and g >= 4:
        why.append(f"He's been unlucky: scoring {sum(al)/g:.1f} a game when his usage says {sum(xl)/g:.1f}. That usually catches up.")
    s3, sa = mean([x.get("snap") for x in u[-3:]]), mean([x.get("snap") for x in u])
    if s3 and sa and s3 - sa >= 8:
        why.append(f"He's on the field more: {s3:.0f}% of snaps lately vs {sa:.0f}% on the season.")
    if tal:
        why.append("Talent check: " + ", and ".join(tal) + ".")
    if sched >= 1.05:
        why.append("Easy schedule the rest of the way.")
    elif sched <= 0.95:
        why.append("Heads up: tough schedule the rest of the way.")
    if not why:
        why.append(f"Steady usage worth about {now:.1f} pts a game, which is close to starter level.")
    owner = "Free agent" if p["t"] == 0 else TNAME.get(p["t"], "?")
    action = "ADD" if p["t"] == 0 else "STASH" if p["t"] == ME else "BUY"
    if action == "ADD" and pos in ONE_ONLY and any(P[x]["pos"] == pos for x in ROSTER[ME]):
        action = "WATCH"   # no backup TE: only worth it as a straight swap
    breakouts.append({"player": n, "pos": pos, "nfl": p["nfl"], "owner": owner, "mine": p["t"] == ME, "action": action, "own": p.get("own"),
                      "score": round(100 * p_starter), "p_starter": r1(100 * p_starter), "p_boom": r1(100 * p_boom), "season": r1(p["avg"]),
                      "usage_now": r1(now), "usage_before": r1(before), "proj": r1(proj), "median": r1(float(np.median(avg))), "threshold": r1(THR[pos]),
                      "trend": [r1(x) for x in xl], "pts": [r1(x) for x in al], "weeks": [x["w"] for x in u], "why": why})
breakouts.sort(key=lambda x: (-x["score"], -x["proj"]))
breakouts = breakouts[:30]
print(f"breakout radar: {len(breakouts)} candidates; top: " + ", ".join(f"{b['player']} {b['score']}%" for b in breakouts[:6]))

# ---------------- league, bubble, my team ----------------
league = []
for t in IDS:
    b = base[t]
    league.append({"id": t, "team": TNAME[t], "me": t == ME, "record": f'{TEAMS[t]["w"]}-{TEAMS[t]["l"]}', "pf": TEAMS[t]["pf"], "status": status[t],
                   "playoffs_pct": r1(b["po"]), "bye_pct": r1(b["bye"]), "seed1_pct": r1(b["s1"]), "champ_pct": r1(b["ch"]), "final_pct": r1(b["fi"]),
                   "win_this_week_pct": r1(b["wk"]), "wk16_lineup": r1(b["means"][SEMI]), "wk17_lineup": r1(b["means"][FINAL])})
league.sort(key=lambda x: (-x["champ_pct"], -x["playoffs_pct"]))
# ---------------- every team's card ----------------
from math import erf as _erf
def best_lu(rost, w):
    """The lineup you'd actually set: anyone likely to play (50%+) at his full projection. The total is what you'd expect after injury odds."""
    _, lu_ = lineup(rost, w, on=lambda n: V[n]["q"][w] >= 0.5, detail=True)
    for x in lu_:
        n = x["player"]; x["pos"] = P[n]["pos"]; x["nfl"] = P[n]["nfl"]; x["opp"] = opp(P[n], w) or "BYE"; x["rank"] = opp_rank(P[n], w)
        x["chance"] = round(V[n]["q"][w], 2); x["exp"] = r1(ev(n, w))
    used = {x["player"] for x in lu_}
    maybe = [{"player": n, "pts": r1(V[n]["v"][w]), "chance": round(V[n]["q"][w], 2)} for n in rost if n not in used and 0 < V[n]["q"][w] < 0.5 and V[n]["v"][w] >= 10]
    return sum(x["exp"] for x in lu_), lu_, maybe
def team_week(t, w):
    tot_, lu_, _ = best_lu(ROSTER[t], w)
    lab = "Final" if w == PO3 else "Semis" if w == PO2 else ("Round 1" if SET.get("playoff_teams") != 4 else "Semis") if w == PO1 else f"Week {w}"
    if SET.get("playoff_teams") == 4 and w == PO2: lab = "Final"
    row = {"w": w, "label": lab, "total": r1(base[t]["means"][w]), "expected": r1(base[t]["means"][w]), "lineup": lu_}   # one number everywhere: the sims' expected score
    g = next(((h, a) for wk, h, a in REM if wk == w and t in (h, a)), None)
    if g:
        o = g[0] if g[1] == t else g[1]
        me_, op_ = base[t]["means"][w], base[o]["means"][w]
        row.update({"opp_id": o, "opponent": TNAME[o], "opp_expected": r1(op_), "opp_record": f'{TEAMS[o]["w"]}-{TEAMS[o]["l"]}',
                    "win_pct": r1(base[t]["wk"]) if w == CUR else r1(50 * (1 + _erf((me_ - op_) / (math.sqrt(team_sd(ROSTER[t], w) ** 2 + team_sd(ROSTER[o], w) ** 2) * math.sqrt(2)))))})
    return row
team_cards = {}
for t in IDS:
    rost = ROSTER[t]
    tw_tot, tw_lu = lineup(rost, CUR, detail=True)
    po_tot, po_lu = lineup(rost, SEMI, detail=True)
    starters = {x["player"] for x in po_lu}
    team_cards[str(t)] = {"id": t, "name": TNAME[t], "me": t == ME, "record": f'{TEAMS[t]["w"]}-{TEAMS[t]["l"]}', "pf": TEAMS[t]["pf"],
        "odds": {"po": r1(base[t]["po"]), "bye": r1(base[t]["bye"]), "ch": r1(base[t]["ch"]), "fi": r1(base[t]["fi"])}, "status": status[t],
        "weekly": [r1(base[t]["means"][w]) for w in WKS], "weeks": WKS, "habit": HABIT.get(t),
        "this_week": {"total": r1(tw_tot), "lineup": tw_lu}, "semis": {"week": SEMI, "total": r1(po_tot), "lineup": po_lu},
        "roster": sorted([{"player": n, "pos": P[n]["pos"], "nfl": P[n]["nfl"], "status": P[n].get("inj"), "value": (PROF.get(n) or {}).get("value"),
                           "ros_pg": r1(ros_pg(n)), "playoff_pts": r1(po_pts(n)), "this_week": r1(ev(n, CUR)), "starter": n in starters} for n in rost],
                         key=lambda x: (not x["starter"], ["QB", "RB", "WR", "TE", "D", "K"].index(x["pos"]) if x["pos"] in ("QB", "RB", "WR", "TE", "D", "K") else 9, -x["playoff_pts"])),
        "schedule": [{"w": wk, "opp": TNAME[a if h == t else h]} for wk, h, a in REM if t in (h, a)],
        "weeks_lu": [team_week(t, w) for w in WKS]}
nextw = min(CUR + 1, PO3)
bubble = []
for t in IDS:
    if t == ME or status[t] == "contender":
        continue
    _, lu = lineup(ROSTER[t], nextw, detail=True)
    by = {}
    for x in lu:
        by.setdefault(x["slot"], []).append(x["pts"])
    weak = min(((s, min(by.get(s, [0]))) for s in SKILL), key=lambda x: x[1])
    starters = {x["player"] for x in lu}
    extra = sorted([n for n in ROSTER[t] if n not in starters and P[n]["pos"] in SKILL and ros(n) > 40], key=lambda n: -ros(n))[:3]
    bubble.append({"team": TNAME[t], "id": t, "record": f'{TEAMS[t]["w"]}-{TEAMS[t]["l"]}', "playoffs_pct": r1(base[t]["po"]), "status": status[t],
                   "needs": weak[0], "weakest_starter_pts": r1(weak[1]), "has_extra": ", ".join(extra) or "none", "blocked": t in NO_TRADE})
bubble.sort(key=lambda x: -x["playoffs_pct"])
my_players = []
for n in ROSTER[ME]:
    p = P[n]
    if p["pos"] == "K":
        continue
    o = {"player": n, "pos": p["pos"], "status": p["inj"], "season_avg": p["avg"], "recent": V[n]["recent"], "value_used": V[n]["base"],
         "playoff_expected": r1(po_pts(n)), "ros_ppg": r1(ros_pg(n))}
    for w, k in [x for x in ((R1, "wk15"), (SEMI, "wk16"), (FINAL, "wk17")) if x[0]]:
        o[k + "_opp"] = opp(p, w) or "BYE"; o[k + "_rank"] = opp_rank(p, w); o[k + "_proj"] = r1(V[n]["v"][w]); o[k + "_chance"] = V[n]["q"][w]
    my_players.append(o)
my_players.sort(key=lambda x: -x["playoff_expected"])
ideal = {}
for w in PLW:
    tot_, lu_ = lineup(ROSTER[ME], w, on=lambda n: V[n]["q"][w] > 0, detail=True)
    for x in lu_:
        x["chance"] = V[x["player"]]["q"][w]; x["opp"] = opp(P[x["player"]], w) or "BYE"; x["rank"] = opp_rank(P[x["player"]], w)
    bench_ = sorted([n for n in ROSTER[ME] if n not in {x["player"] for x in lu_} and V[n]["q"][w] > 0], key=lambda n: -V[n]["v"][w])[:4]
    ideal[w] = {"total": r1(mine["means"][w]), "lineup": lu_, "next_up": [{"player": n, "pts": r1(V[n]["v"][w]), "pos": P[n]["pos"]} for n in bench_]}
healthy = {w: r1(lineup(ROSTER[ME], w, on=lambda n: V[n]["v"][w] > 0 and P[n].get("inj") not in ("OUT", "INJURY_RESERVE") or n in AVAIL)) for w in PLW}
tot, lu, _ = best_lu(ROSTER[ME], CUR)
starters = {x["player"] for x in lu}
this_week = {"week": CUR, "total": r1(mine["means"][CUR]), "lineup": lu,
             "bench": [{"player": n, "pos": P[n]["pos"], "pts": r1(ev(n, CUR))} for n in sorted(ROSTER[ME], key=lambda n: -ev(n, CUR)) if n not in starters]}
my_game = next(([h, a] for wk, h, a in REM if wk == CUR and ME in (h, a)), None)
if my_game:
    o = my_game[0] if my_game[1] == ME else my_game[1]
    this_week["opponent"] = TNAME[o]; this_week["win_pct"] = r1(mine["wk"]); this_week["opp_proj"] = r1(base[o]["means"][CUR]); this_week["opp_id"] = o

# ---------------- live game day: real points so far + what's left, updated every run during games ----------------
live_out = None
try:
    if my_game and LV and str(ME) in LV and str(o) in LV:
        a_, b_ = side_live(ME), side_live(o)
        started = any(r["state"] != "pre" for r in a_["rows"] + b_["rows"] if r["kick"])
        done = not (a_["pre"] or a_["live"] or b_["pre"] or b_["live"])
        sd_l = math.sqrt(SD_K ** 2 * (a_["var"] + b_["var"]) + 1e-6)
        diff = a_["pts"] + a_["left"] - b_["pts"] - b_["left"]
        wp = (100.0 if diff > 0 else 0.0 if diff < 0 else 50.0) if done or sd_l < 0.5 else 50 * (1 + math.erf(diff / (sd_l * math.sqrt(2))))
        for x_ in (a_, b_):
            x_.pop("var")
        live_out = {"active": started and not done, "final": done and started, "week": CUR, "win_pct": r1(wp), "me": {"name": TNAME[ME], **a_}, "opp": {"name": TNAME[o], "id": o, **b_}, "at": M["at"]}
except Exception as ex_:
    print("live failed", ex_)


# ---------------- week by week: my best lineup every week, and who I'm playing ----------------
from math import erf, sqrt
def lu_rows(rost, w):
    tot_, lu_, _ = best_lu(rost, w)
    return tot_, lu_
schedule = []
for w in WKS:
    tot_, lu_ = lu_rows(ROSTER[ME], w)
    used = {x["player"] for x in lu_}
    bench_ = [{"player": n, "pos": P[n]["pos"], "pts": r1(V[n]["v"][w]), "chance": round(V[n]["q"][w], 2), "opp": opp(P[n], w) or "BYE", "nfl": P[n]["nfl"]} for n in sorted(ROSTER[ME], key=lambda n: -ev(n, w)) if n not in used][:7]
    byes = [n for n in ROSTER[ME] if not opp(P[n], w)]
    hurt = [n for n in ROSTER[ME] if n in V and V[n]["q"][w] < 0.6 and opp(P[n], w)]
    _, _, maybe_ = best_lu(ROSTER[ME], w)
    row = {"maybe": maybe_, "w": w, "kind": "reg" if w <= REG else "po", "label": f"Week {w}" + ("" if w <= REG else " · " + ("Round 1" if w == PO1 else "Semis" if w == PO2 else "Final") if SET.get("playoff_teams") != 4 else ""),
           "total": r1(mine["means"][w]), "lineup": lu_, "bench": bench_, "byes": byes, "hurt": hurt}
    g = next(((h, a) for wk, h, a in REM if wk == w and ME in (h, a)), None)
    if g:
        o = g[0] if g[1] == ME else g[1]
        ot, olu = lu_rows(ROSTER[o], w)
        row.update({"opponent": TNAME[o], "opp_id": o, "opp_total": r1(base[o]["means"][w]), "opp_lineup": olu,
                    "win_pct": r1(mine["wk"]) if w == CUR else r1(50 * (1 + erf((base[ME]["means"][w] - base[o]["means"][w]) / (sqrt(team_sd(ROSTER[ME], w) ** 2 + team_sd(ROSTER[o], w) ** 2) * sqrt(2)))))})
    if w == PO1 and SET.get("playoff_teams") != 4:
        row["note"] = f"You have a {mine['bye']:.0f}% chance at a bye this week."
    schedule.append(row)


# ---------------- start/sit toss-ups: close calls in this week's lineup ----------------
def Phi(x):
    return 0.5 * (1 + erf(x / sqrt(2)))
def psd(n, mu):
    sd_ = (PROF.get(n) or {}).get("sd")
    return max(sd_ or 0, 0.45 * mu, 3.0)
tossups = []
sw0 = schedule[0] if schedule else None
if sw0:
    st_ = sw0["lineup"]; used_ = {x["player"] for x in st_}
    benchp = [n for n in ROSTER[ME] if n not in used_ and ev(n, CUR) > 0]
    for x in st_:
        sn = x["player"]; ms = ev(sn, CUR)
        alts = [n for n in benchp if P[n]["pos"] in ELIG.get(x["slot"], ()) and ev(n, CUR) >= ms - 2.5]
        if not alts:
            continue
        a = max(alts, key=lambda n: ev(n, CUR)); ma = ev(a, CUR)
        pw = Phi((ms - ma) / sqrt(psd(sn, ms) ** 2 + psd(a, ma) ** 2))
        pa, pb = PROF.get(sn) or {}, PROF.get(a) or {}
        notes = []
        if V[sn]["q"][CUR] < 1: notes.append(f"{sn} is {round(100 * V[sn]['q'][CUR])}% to play, so if he's ruled out, {a} is your guy.")
        if (pb.get("ceiling") or 0) - (pa.get("ceiling") or 0) >= 3: notes.append(f"{a} has the higher ceiling ({pb['ceiling']} vs {pa.get('ceiling')}). Go with him if you need a big week.")
        if (pa.get("floor") or 0) - (pb.get("floor") or 0) >= 2: notes.append(f"{sn} is safer (floor {pa['floor']} vs {pb.get('floor')}).")
        ra, rb = opp_rank(P[sn], CUR), opp_rank(P[a], CUR)
        if ra and rb and abs(ra - rb) >= 10: notes.append(f"Matchups: {sn} vs #{ra}, {a} vs #{rb} (32 = easiest).")
        call = f"Start {sn}" if pw >= 0.55 else "Coin flip" if pw >= 0.45 else f"Start {a}"
        # what actually matters is beating THIS opponent: a higher-variance guy can be right when you're the underdog
        win_s = win_a = None
        if my_game:
            o_ = my_game[0] if my_game[1] == ME else my_game[1]
            M_, O_ = base[ME]["means"][CUR], base[o_]["means"][CUR]
            S2 = team_sd(ROSTER[ME], CUR) ** 2 + team_sd(ROSTER[o_], CUR) ** 2
            win_s = Phi((M_ - O_) / sqrt(S2))
            S2a = max(25.0, S2 - psd(sn, ms) ** 2 + psd(a, ma) ** 2)
            win_a = Phi((M_ - ms + ma - O_) / sqrt(S2a))
            if win_a - win_s >= 0.005:
                call = f"Start {a}"
                notes.insert(0, f"Starting {a} raises your chance to beat {TNAME[o_]} from {round(100 * win_s)}% to {round(100 * win_a)}%" + (" because you're the underdog and he has more upside." if M_ < O_ and ma < ms else "."))
            elif win_s - win_a >= 0.005:
                notes.insert(0, f"Keeping {sn} gives you a {round(100 * win_s)}% chance to win vs {round(100 * win_a)}% with {a}" + (" (you're favored, so the safer floor helps)." if M_ > O_ and ms < ma else "."))
        tossups.append({"win_start": r1(100 * win_s) if win_s is not None else None, "win_alt": r1(100 * win_a) if win_a is not None else None,
                        "slot": nice_slot(x["slot"]), "start": sn, "start_pts": r1(ms), "alt": a, "alt_pts": r1(ma), "p_start_better": r1(100 * pw), "call": call, "notes": notes,
                        "start_opp": opp(P[sn], CUR) or "BYE", "alt_opp": opp(P[a], CUR) or "BYE"})
    tossups.sort(key=lambda t: abs(t["p_start_better"] - 50))

# ---------------- claim or skip on each waiver idea ----------------
BRK = {b["player"]: b for b in breakouts}
WEQ = max(1, len(REGW) + WGT["playoff_week_weight"] * len(PW))   # my_score counts playoff weeks double
for x in waivers:
    b = BRK.get(x["player"]); cp = x.get("change_pts")
    if (cp is not None and cp >= 0.5 and x["ros_gain"] / WEQ >= 1) or x["ros_gain"] / WEQ >= 1.5:
        x["verdict"], x["why"] = "CLAIM", f"Real upgrade: about {x['ros_gain'] / WEQ:+.1f} pts a week in your lineup the rest of the way" + (f", title odds {cp:+.1f}%." if cp is not None and abs(cp) >= 1 else ".")
    elif x["this_week_gain"] >= 3:
        x["verdict"], x["why"] = "CLAIM", f"Fills a hole this week ({x['this_week_gain']:+.1f} pts). You can drop him again after."
    elif b and b["score"] >= 40 and x["drop"] not in {y["player"] for y in (sw0["lineup"] if sw0 else [])} and x["drop"] not in {t["alt"] for t in tossups} | {t["start"] for t in tossups} and x["ros_gain"] >= -1:
        x["verdict"], x["why"] = "CLAIM", f"Breakout radar gives him {b['score']}% to become a weekly starter. Cheap lottery ticket for {x['drop']}."
    else:
        x["verdict"], x["why"] = "SKIP", f"Small upgrade: {x['this_week_gain']:+.1f} this week, about {x['ros_gain'] / WEQ:+.1f} a week after that."
for x in waivers:
    if x.get("fill_for"):
        x["why"] = (x.get("why") or "") + f" Fill-in only: keep {x['fill_for']}, and drop {x['player']} once he's back."
# ---------------- is he worth your waiver priority? (rolling waivers: a claim sends you to the back of the line) ----------------
MY_WV = TEAMS[ME].get("waiver"); NT_ = len(TEAMS)
for x in waivers:
    if x["verdict"] != "CLAIM":
        continue
    p_ = P[x["player"]]
    if "wv" in p_ and not p_["wv"]:
        x["priority"] = "Free agent right now: add him anytime, it doesn't cost your waiver spot."
        continue
    if MY_WV is None or SET.get("waiver_type") == "FAAB":
        continue
    hot = (p_.get("own_chg") or 0) >= 2 or (p_.get("own") or 0) >= 20   # other managers are going after him
    big = x["ros_gain"] / WEQ >= 2.5 or (x.get("change_pts") or 0) >= 2 or x["this_week_gain"] >= 5
    if MY_WV >= NT_ * 2 / 3:
        x["priority"] = f"Worth it. You're #{MY_WV} of {NT_} in waiver order already, so a claim barely costs you anything."
    elif not hot:
        x["priority"] = f"Save your #{MY_WV} waiver spot. Barely anyone is adding him ({p_.get('own') or 0}% rostered), so grab him as a free agent once waivers clear."
    elif big:
        x["priority"] = f"Worth burning your #{MY_WV} waiver spot. He's a real upgrade and other teams are adding him."
    else:
        x["priority"] = f"Close call. You're #{MY_WV} in waiver order, and that top spot could land a starter if someone gets hurt before the playoffs. Only claim him if you need him this week."
waivers.sort(key=lambda x: (x["verdict"] != "CLAIM", -(x["ros_gain"] + 2 * x["this_week_gain"])))
CLAIMED = {x["player"] for x in waivers if x["verdict"] == "CLAIM"}
seen_drop = {}
for x in waivers:   # one claim per guy you'd drop: the best one wins, the rest are backups
    if x["verdict"] == "CLAIM":
        if x["drop"] in seen_drop:
            x["verdict"], x["why"] = "SKIP", f"Backup plan if {seen_drop[x['drop']]} is gone. " + x["why"]
        else:
            seen_drop[x["drop"]] = x["player"]

for b in breakouts:   # the breakout tab and the waiver tab should never disagree
    if b["action"] == "ADD" and b["player"] not in {x["player"] for x in waivers if x["verdict"] == "CLAIM"}:
        b["action"] = "WATCH"
# ---------------- this week's to-do list ----------------
todo = list(FILL_TODO)
if sw0:
    for x in sw0["lineup"]:
        if x["opp"] != "BYE" and x["chance"] >= 0.8:
            continue
        pos_ = P[x["player"]]["pos"]
        fa_ = max([w for w in waivers if w["pos"] == pos_ and w["this_week_gain"] > 0], key=lambda w: w["this_week_gain"], default=None)
        if not fa_ and x["opp"] == "BYE":   # bye week: stream the best free agent for just this week
            bf = max([n for n, q_ in P.items() if q_["t"] == 0 and q_["pos"] == pos_ and opp(q_, CUR)], key=lambda n: ev(n, CUR), default=None)
            if bf and ev(bf, CUR) > 0:
                fa_ = {"player": bf, "drop": x["player"] if pos_ in ONE_ONLY and x["player"] not in BACK and x["opp"] != "BYE" else (next((b for b in bench if P[b]["pos"] not in ONE_ONLY), None) or x["player"]), "this_week_gain": r1(ev(bf, CUR))}
        alt_ = next((b for b in sw0["bench"] if b["opp"] != "BYE" and b["pos"] in ELIG.get(x["slot"], ()) and b["pts"] > 0), None)
        what = "is on bye" if x["opp"] == "BYE" else f"might not play ({round(100 * x['chance'])}%)"
        likely = x["opp"] != "BYE" and x["chance"] >= 0.5
        if likely:
            fix = (f"If he's ruled out, start {alt_['player']} ({alt_['pts']})." if alt_ else f"If he's ruled out, {fa_['player']} is the best pickup." if fa_ else "Check his status before kickoff.")
        else:
            fix = (f"Stream {fa_['player']} this week: add him, drop {fa_['drop']} ({fa_['this_week_gain']:+.1f} pts). Grab your guy back after if he's still there." if fa_ and fa_["drop"] == x["player"] else f"Add {fa_['player']} and drop {fa_['drop']} ({fa_['this_week_gain']:+.1f} pts).") if fa_ else f"Start {alt_['player']} ({alt_['pts']}) instead." if alt_ else "Check his status before kickoff."
        todo.append({"urgent": x["opp"] == "BYE" or x["chance"] < 0.5, "icon": "🚨" if x["opp"] == "BYE" else "🩹", "title": f"{x['player']} {what}", "detail": fix, "tab": "home"})
for w in [w for w in waivers if w["verdict"] == "CLAIM"][:2]:
    if any(w["player"] in t["detail"] or w["drop"] in t["detail"] for t in todo):
        continue
    todo.append({"urgent": False, "icon": "📥", "title": f"Claim {w['player']}, drop {w['drop']}", "detail": w["why"], "tab": "waivers"})
_st = (stream_plan.get("stash") or [])[:1]
if _st and PLW and CUR >= PLW[0] - 3 and not any(_st[0]["player"] in t_["title"] for t_ in todo):
    x_ = _st[0]
    todo.append({"urgent": False, "icon": "🏆", "title": f"Playoff stash: add {x_['player']}, drop {x_['drop']}",
                 "detail": f"+{x_['gain']} lineup pts over weeks {', '.join(str(w['week']) for w in x_['weeks'])} (" + ", ".join(f"{w['opp']}" for w in x_["weeks"]) + "). Grab him before someone else does.", "tab": "waivers"})
for t in tossups[:1]:
    if 45 <= t["p_start_better"] <= 55:
        todo.append({"urgent": False, "icon": "🤔", "title": f"Toss-up at {t['slot']}: {t['start']} or {t['alt']}", "detail": f"{t['start']} {t['start_pts']} vs {t['alt']} {t['alt_pts']}. " + " ".join(t["notes"][:1]), "tab": "home"})
rt = next((x for x in trades if x["kind"] == "realistic" and x["change_pts"] >= 1.5), None)
if rt:
    todo.append({"urgent": False, "icon": "🤝", "title": f"Offer {rt['give']} for {rt['get']} ({rt['partner']})", "detail": f"Title odds {rt['change_pts']:+.1f}%. {rt['pitch']}", "tab": "trades"})
DL = SET.get("trade_deadline")
DL_DAYS = None
if DL:
    DL_DAYS = (DL / 1000 - time.time()) / 86400
    if 0 <= DL_DAYS <= 10:
        todo.append({"urgent": DL_DAYS <= 3, "icon": "⏳", "title": f"Trade deadline in {max(1, round(DL_DAYS))} day{'s' if round(DL_DAYS) != 1 else ''}", "detail": "After that, trades lock for the season. Send any offers you want before then.", "tab": "trades"})
if not todo:
    todo.append({"urgent": False, "icon": "✅", "title": "You're all set this week", "detail": "Lineup is full, no must-have waiver claims, no trade worth forcing.", "tab": "home"})

# ---------------- change log vs last pull ----------------
changes = []
if PREV_P.exists():
    prev = json.loads(PREV_P.read_text())
    ptn = {t["id"]: t["name"] for t in prev["teams"]}
    old = {p["n"]: p["t"] for p in prev["players"]}
    for n, p in P.items():
        a, b = old.get(n, 0), p["t"]
        if a == b:
            continue
        if a == 0 and b:
            changes.append({"type": "add", "text": f"{TNAME[b]} added {n}"})
        elif a and b == 0:
            changes.append({"type": "drop", "text": f"{ptn.get(a, a)} dropped {n}"})
        elif a and b:
            changes.append({"type": "trade", "text": f"{n}: {ptn.get(a, a)} → {TNAME[b]}"})
    for n, p in P.items():
        q = next((x for x in prev["players"] if x["n"] == n), None)
        if q and p["t"] and q.get("inj") != p.get("inj") and p["pos"] in SKILL:
            changes.append({"type": "injury", "text": f"{n} ({TNAME.get(p['t'], 'FA')}): {q.get('inj')} → {p.get('inj')}"})


# ---------------- lineup lock + starters whose status just changed ----------------
from zoneinfo import ZoneInfo as _ZI
import datetime as _dt
lock = None
if sw0:
    ks = sorted(((KICK.get(CUR) or {}).get(P[x["player"]]["nfl"]), x["player"]) for x in sw0["lineup"] if (KICK.get(CUR) or {}).get(P[x["player"]]["nfl"]))
    if ks:
        k0 = _dt.datetime.strptime(ks[0][0], "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=_dt.timezone.utc)
        firsts = [n for k, n in ks if k == ks[0][0]]
        local = k0.astimezone(_ZI("America/Los_Angeles"))
        when = local.strftime("%a %-I:%M %p")
        lock = {"first": ks[0][0], "when_pt": when, "players": firsts, "games": {n: k for k, n in ks}}
        hrs = (k0 - _dt.datetime.now(_dt.timezone.utc)).total_seconds() / 3600
        if 0 < hrs <= 96:
            todo.insert(0, {"urgent": hrs <= 24, "icon": "🔒", "title": f"Set your lineup by {when} PT", "detail": f"{', '.join(firsts)} {'plays' if len(firsts) == 1 else 'play'} first. Players lock when their game starts.", "tab": "home"})
starters_now = {x["player"] for x in (sw0["lineup"] if sw0 else [])}
for c_ in changes:
    if c_["type"] == "injury":
        nm = c_["text"].split(" (")[0]
        if nm in starters_now:
            todo.insert(0, {"urgent": True, "icon": "📣", "title": f"Status change: {nm}", "detail": c_["text"].split(": ", 1)[-1].replace("None", "healthy") + ". Recheck your lineup.", "tab": "home"})

# ---------------- weekly report card: save this week's projections, grade past weeks against what happened ----------------
ARCH_P = ROOT / "data" / LID / "proj_archive.json"
ARCH = json.loads(ARCH_P.read_text()) if ARCH_P.exists() else {}
snap_ = {"players": {}, "teams": {str(t): r1(base[t]["means"][CUR]) for t in IDS}, "games": []}
for n, p in P.items():
    if p["pos"] in ("QB", "RB", "WR", "TE") and V[n].get("model_cur") is not None and (p["t"] or (p.get("proj") or 0) >= 5):
        snap_["players"][n] = [V[n]["model_cur"], p.get("proj"), SLP.get(n), PROPS.get(n), V2P.get(n), V[n]["v"].get(CUR)]   # last two (v2 model, the final number we show) saved from week 15 on so the blend itself can be graded
for wk, h, a in REM:
    if wk == CUR:
        snap_["games"].append([h, a, r1(base[h]["wk"])])
_has_e = lambda sn: sum(1 for v in sn["players"].values() if v[1] is not None)
_nowz = _dtl.datetime.now(_dtl.timezone.utc).strftime("%Y-%m-%dT%H:%M")
_off = {t for t, k in (KICK.get(CUR) or {}).items() if k and k[:16] <= _nowz}   # teams already kicked off this week
if str(CUR) not in ARCH:
    ARCH[str(CUR)] = snap_
else:
    # Dec 15 2026: player by player. The old all-or-nothing check (update only if the new snapshot has as many players) froze week 13 on Tuesday
    # morning after a few drops, so the report card and the learned weights graded stale numbers. Now each player keeps updating until his own kickoff.
    _old = ARCH[str(CUR)]
    if not _off or _has_e(snap_) >= _has_e(_old):
        _old["teams"], _old["games"] = snap_["teams"], snap_["games"]
    for n, v_ in snap_["players"].items():
        if n not in _old["players"] or (v_[1] is not None and P[n]["nfl"] not in _off):
            _old["players"][n] = v_
ARCH_P.write_text(json.dumps(ARCH, separators=(",", ":")))
report = []
for wk_s, sn in sorted(ARCH.items(), key=lambda x: int(x[0])):
    W = int(wk_s)
    if W >= CUR:
        continue
    pe_m, pe_e, n_, ne_, pm_e = 0.0, 0.0, 0, 0, 0.0
    pe_s, ns_, pe_o, no_ = 0.0, 0, 0.0, 0
    for n, vals in sn["players"].items():
        m_, e_ = vals[0], vals[1]; s_ = vals[2] if len(vals) > 2 else None; o_ = vals[3] if len(vals) > 3 else None
        act = actual(n, W)
        if act is None:
            continue
        if s_ is not None:
            pe_s += abs(s_ - act); ns_ += 1
        if o_ is not None:
            pe_o += abs(o_ - act); no_ += 1
        pe_m += abs(m_ - act); n_ += 1
        if e_ is not None:
            pe_e += abs(e_ - act); pm_e += abs(m_ - act); ne_ += 1
    te, tn = 0.0, 0
    for t, pr_ in sn["teams"].items():
        a_ = (TEAMS.get(int(t)) or {}).get("scores", {}).get(str(W))
        if a_:
            te += abs(pr_ - a_); tn += 1
    calls, right, brier = 0, 0, 0.0
    for h, a, ph in sn["games"]:
        sh, sa = (TEAMS.get(h) or {}).get("scores", {}).get(str(W)), (TEAMS.get(a) or {}).get("scores", {}).get(str(W))
        if sh is None or sa is None:
            continue
        hw = 1.0 if sh > sa else 0.0
        calls += 1; right += int((ph >= 50) == (hw == 1)); brier += (ph / 100 - hw) ** 2
    pairs_ok, pairs_n = 0, 0
    byp = {}
    for n, vals in sn["players"].items():
        m_ = vals[0]
        act = actual(n, W)
        if act is not None and n in P: byp.setdefault(P[n]["pos"], []).append((m_, act))
    for L_ in byp.values():
        for i in range(len(L_)):
            for j in range(i + 1, len(L_)):
                if abs(L_[i][0] - L_[j][0]) <= 3 and L_[i][1] != L_[j][1]:
                    pairs_n += 1; pairs_ok += int((L_[i][0] > L_[j][0]) == (L_[i][1] > L_[j][1]))
    if n_:
        report.append({"startsit_pct": r1(100 * pairs_ok / pairs_n) if pairs_n else None, "w": W, "players": n_, "model_mae": r1(pe_m / n_), "espn_mae": r1(pe_e / ne_) if ne_ else None, "sleeper_mae": r1(pe_s / ns_) if ns_ else None, "props_mae": r1(pe_o / no_) if no_ else None, "model_mae_vs_espn": r1(pm_e / ne_) if ne_ else None, "team_mae": r1(te / tn) if tn else None,
                       "games": calls, "picked_right": right, "brier": round(brier / calls, 3) if calls else None})

# ---------------- title odds every week this season ----------------
# Past weeks: what a simple model would have said at that time, using only the scores up to that week (no hindsight).
# Current week: the full model. Your roster moves are marked on the weeks they happened.
season_odds = {"weeks": [], "moves": {}}
try:
    SP = M.get("sched_past") or []
    rng_b = np.random.default_rng(7)
    NB = 6000
    NPb = 4 if SET.get("playoff_teams") == 4 else 6
    allg = SP + [m for m in M["sched"] if m[0] <= REG]
    def backsim(k):
        w0 = {t: 0.0 for t in IDS}; pf0 = {t: 0.0 for t in IDS}
        for wk_, h_, a_ in SP:
            if wk_ <= k:
                sh, sa = TEAMS[h_]["scores"].get(str(wk_), 0), TEAMS[a_]["scores"].get(str(wk_), 0)
                w0[h_] += (sh > sa) + 0.5 * (sh == sa); w0[a_] += (sa > sh) + 0.5 * (sh == sa); pf0[h_] += sh; pf0[a_] += sa
        mu = np.array([np.mean([v for w_, v in TEAMS[t]["scores"].items() if int(w_) <= k and v > 0] or [100]) for t in IDS])
        lg_ = mu.mean(); mu = (k * mu + 2 * lg_) / (k + 2)   # early weeks: lean on the league average
        wins = np.tile(np.array([w0[t] for t in IDS]), (NB, 1)); pf = np.tile(np.array([pf0[t] for t in IDS]), (NB, 1))
        for wk_, h_, a_ in allg:
            if wk_ <= k:
                continue
            sc_ = mu[None, :] + EMP_SD * rng_b.standard_normal((NB, len(IDS)))
            hw = sc_[:, IX[h_]] > sc_[:, IX[a_]]
            wins[:, IX[h_]] += hw; wins[:, IX[a_]] += ~hw; pf[:, IX[h_]] += sc_[:, IX[h_]]; pf[:, IX[a_]] += sc_[:, IX[a_]]
        seeds = np.argsort(-(wins * 100000 + pf), axis=1, kind="stable")
        def g():
            return mu[None, :] + EMP_SD * rng_b.standard_normal((NB, len(IDS)))
        r_ = np.arange(NB)
        def pick(a, b):
            G = g(); return np.where(G[r_, a] > G[r_, b], a, b), np.where(G[r_, a] > G[r_, b], b, a)
        s_ = [seeds[:, i] for i in range(NPb)]
        if NPb == 6:
            w36, _ = pick(s_[2], s_[5]); w45, _ = pick(s_[3], s_[4]); f1, _ = pick(s_[0], w45); f2, _ = pick(s_[1], w36)
        else:
            f1, _ = pick(s_[0], s_[3]); f2, _ = pick(s_[1], s_[2])
        ch_, _ = pick(f1, f2)
        me_ = IX[ME]
        return r1(100 * (ch_ == me_).mean()), r1(100 * (seeds[:, :NPb] == me_).any(axis=1).mean())
    if SP:
        for k in range(0, CUR):
            c_, p_ = backsim(k)
            season_odds["weeks"].append({"w": k + 1, "title": c_, "playoffs": p_, "est": True})   # odds going into week k+1
    season_odds["now"] = {"w": CUR, "title": r1(mine["ch"]), "playoffs": r1(mine["po"])}   # the full model, shown as its own dot (the line stays one model all season)
    _tp = ROOT / "data" / LID / "transactions.json"
    if _tp.exists():
        PIDN = {p["id"]: n for n, p in P.items() if p.get("id") is not None}
        for t_ in json.loads(_tp.read_text()):
            if t_.get("type") not in ("FREEAGENT", "WAIVER", "TRADE_ACCEPT", "TRADE_UPHOLD") or (t_.get("status") not in ("EXECUTED", None)) or (t_.get("type") != "TRADE_ACCEPT" and t_.get("status") != "EXECUTED"):
                continue
            _g = [i for i in t_["items"] if i.get("to") == ME]; _v = [i for i in t_["items"] if i.get("from") == ME]
            got = [PIDN[i["pid"]] for i in _g if i["pid"] in PIDN] + ([f"{sum(1 for i in _g if i['pid'] not in PIDN)} other"] if any(i["pid"] not in PIDN for i in _g) else [])
            gave = [PIDN[i["pid"]] for i in _v if i["pid"] in PIDN] + ([f"{sum(1 for i in _v if i['pid'] not in PIDN)} other"] if any(i["pid"] not in PIDN for i in _v) else [])
            if not got and not gave:
                continue
            txt = ("Trade: " if "TRADE" in str(t_.get("type")) else "") + ", ".join([f"+{x}" for x in got] + [f"-{x}" for x in gave])
            L_ = season_odds["moves"].setdefault(str(t_["w"]), [])
            if txt not in L_ and txt.replace("Trade: ", "") not in L_:
                L_.append(txt)
except Exception as ex_:
    print("season odds failed", ex_)

hist_p = OUT / "history.json"
hist = json.loads(hist_p.read_text()) if hist_p.exists() else {"runs": [], "moves": []}
stamp = M["at"]
if changes:
    hist["moves"] = ([{"at": stamp, **c} for c in changes] + hist["moves"])[:300]
if hist["runs"] and hist["runs"][-1]["at"] == stamp:
    hist["runs"].pop()   # same ESPN data, newer model: replace the row instead of keeping a stale one
if True:
    hist["runs"].append({"at": stamp, "week": CUR, "champ_pct": r1(mine["ch"]), "final_pct": r1(mine["fi"]), "playoffs_pct": r1(mine["po"]),
                         "bye_pct": r1(mine["bye"]), "seed1_pct": r1(mine["s1"])})
    hist["runs"] = hist["runs"][-400:]
prev_run = hist["runs"][-2] if len(hist["runs"]) > 1 else None

# ---------------- my take (plain-English, written from the numbers) ----------------
take = []
ch = mine["ch"]
lead = max((x for x in league if not x["me"]), key=lambda x: x["champ_pct"])
if mine["bye"] >= 85:
    take.append(f"The bye is close to locked ({r1(mine['bye'])}%), so your season is really two games: Week {PO2} and Week {PO3}. Every move below is judged mostly on those two lineups, with Weeks {CUR + 1} to {REG} still counted so nobody who stinks until then sneaks in.")
elif mine["po"] >= 90:
    take.append(f"You're in ({r1(mine['po'])}%) but the bye isn't safe yet ({r1(mine['bye'])}%). Regular season wins still matter a lot.")
else:
    take.append(f"Playoffs aren't safe ({r1(mine['po'])}%). Win now beats playoff matchups right now.")
take.append(f"You win it all in {r1(ch)}% of sims" + (f" ({'up' if ch > prev_run['champ_pct'] else 'down'} from {prev_run['champ_pct']}% last update)" if prev_run and abs(ch - prev_run["champ_pct"]) >= 1 else "") + f". Your biggest threat is {lead['team']} at {lead['champ_pct']}%.")
okr = [x for x in trades if x["kind"] == "realistic" and not x["blocked"] and x["change_pts"] > 0]
if rt and rt in okr:
    okr = [rt] + [x for x in okr if x is not rt]   # same "best trade" as the to-do list
if okr:
    b = okr[0]
    take.append(f"Best trade they'd likely accept ({b.get('accept_pct', '?')}% yes): {b['give']} for {b['get']} with {b['partner']}. Title odds +{b['change_pts']}.")
    if len(okr) > 1:
        b2 = next((x for x in okr[1:] if not set(x["give"].split(" + ")) & set(b["give"].split(" + "))), okr[1])
        take.append(f"Backup plan: {b2['give']} for {b2['get']} ({b2['partner']}), +{b2['change_pts']}.")
st = [x for x in trades if x["kind"] == "stretch" and not x["blocked"]]
if st:
    take.append(f"Swing big if they bite: {st[0]['give']} for {st[0]['get']} ({st[0]['partner']}) is worth +{st[0]['change_pts']}, but it hurts their lineup so expect a no unless they're desperate.")
if swing and abs(swing[0]["change_pts"]) >= 3:
    take.append(f"Biggest risk: {swing[0]['what'].replace(' out for the playoffs', '')} getting hurt costs you {abs(swing[0]['change_pts'])}% in title odds. Make sure you have a real backup there.")
wtop = next((x for x in waivers if x.get("verdict") == "CLAIM" and x["ros_gain"] / WEQ >= 1), None)
if wtop:
    take.append(f"Waivers: {wtop['player']} ({wtop['pos']}) for {wtop['drop']} adds about {wtop['ros_gain'] / WEQ:+.1f} pts a week to your lineup.")

summary = {"at": M["at"], "built": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "league": M.get("league_name") or LCFG.get("name") or LID, "league_id": LID, "week": CUR, "reg_end": REG,
           "playoff_weeks": [PO1, PO2, PO3], "po_view": [R1, SEMI, FINAL], "weighted_weeks": PW, "me": ME, "my_team": TNAME[ME],
           "kpis": {k: r1(mine[k]) for k in ("ch", "fi", "po", "bye", "s1")}, "healthy_lineup": healthy, "ideal_lineups": ideal, "tiers": TIERS,
           "expected_lineup": {w: r1(mine["means"][w]) for w in PLW}, "take": take, "this_week": this_week, "swing": swing,
           "sims": A["sims"], "bracket": {k: sorted([{"team": TNAME[t], "id": t, "pct": r1(v["pct"]), "win": r1(v["win"])} for t, v in d.items()], key=lambda x: -x["pct"])[:5] for k, d in base["_bracket"].items()}, "stack": STACK, "bias": BIAS, "market_source": MKT_SRC, "lock": lock, "trade_deadline": SET.get("trade_deadline"), "backtest": BT, "report_card": report, "variance": {"league_actual_sd": r1(EMP_SD), "scale": round(SD_K, 2)}, "assumptions": {"avail": AVAIL, "override": OVR},
           "settings": {k: v for k, v in SET.items() if k != "scoring"}, "scoring": SC, "overrides": OVR_SET}
tester = {"sdk": round(SD_K, 3), "rho": [[sorted(k)[0], sorted(k)[-1], v] for k, v in RHO.items()], "weeks": WKS, "cur": CUR, "reg": REG, "po": [PO1, PO2, PO3], "np": 4 if SET.get("playoff_teams") == 4 else 6, "me": ME, "sd": SD,
          "slots": SLOTS, "elig": ELIG,
          "teams": [{"id": t, "name": TNAME[t], "wins": TEAMS[t]["w"] + 0.5 * TEAMS[t].get("t", 0), "pf": TEAMS[t]["pf"]} for t in IDS],
          "sched": REM, "players": [{"n": n, "pos": p["pos"], "t": p["t"], "nfl": p["nfl"], "e": [r1(ev(n, w)) for w in WKS], "v": [r1(V[n]["v"][w]) for w in WKS], "q": [round(V[n]["q"][w], 2) for w in WKS], "s": [r1(p_sd(n, ev(n, w))) for w in WKS]}
                                    for n, p in P.items() if ros(n) + ev(n, CUR) > 3 or p["t"] == ME]}
# ---------------- what changed since about a day ago ----------------
changes = []
STATUS_TXT = {"ACTIVE": "healthy", "QUESTIONABLE": "questionable", "DOUBTFUL": "doubtful", "OUT": "OUT", "INJURY_RESERVE": "on IR", "SUSPENSION": "suspended"}
try:
    import datetime as _dtc
    _sp = ROOT / "data" / LID / "daily_snap.json"
    _now = _dtc.datetime.now(_dtc.timezone.utc)
    snap_now = {"at": _now.isoformat(), "ch": r1(mine["ch"]), "po": r1(mine["po"]), "bye": r1(mine["bye"]),
                "inj": {n: (P[n].get("inj") or "ACTIVE") for n in ROSTER[ME]}, "roster": sorted(ROSTER[ME]),
                "trades": [f"{t['give']} for {t['get']}" for t in trades[:5]], "claims": [x["player"] for x in waivers if x.get("verdict") == "CLAIM"],
                "rank": {str(t): r1(base[t]["ch"]) for t in IDS}}
    S_ = json.loads(_sp.read_text()) if _sp.exists() else {}
    prev, cur_ = S_.get("prev"), S_.get("cur")
    if not cur_ or (_now - _dtc.datetime.fromisoformat(cur_["at"])).total_seconds() > 20 * 3600:
        prev, cur_ = cur_, snap_now   # roll the snapshot about once a day
    else:
        cur_ = cur_   # keep today's baseline; compare against yesterday's
    _sp.write_text(json.dumps({"prev": prev, "cur": cur_}, separators=(",", ":")))
    if prev:
        hrs = round((_now - _dtc.datetime.fromisoformat(prev["at"])).total_seconds() / 3600)
        d_ = snap_now["ch"] - prev["ch"]
        if abs(d_) >= 0.5:
            changes.append({"icon": "📈" if d_ > 0 else "📉", "text": f"Title odds {prev['ch']}% → {snap_now['ch']}% ({d_:+.1f})"})
        dp_ = snap_now["po"] - prev["po"]
        if abs(dp_) >= 1:
            changes.append({"icon": "🎟️", "text": f"Playoff odds {prev['po']}% → {snap_now['po']}%"})
        for n_, st_ in snap_now["inj"].items():
            was = (prev.get("inj") or {}).get(n_)
            if was and was != st_:
                changes.append({"icon": "✅" if st_ == "ACTIVE" else "🚑", "text": f"{n_}: {STATUS_TXT.get(was, was)} → {STATUS_TXT.get(st_, st_)}"})
        added = set(snap_now["roster"]) - set(prev.get("roster") or []); dropped = set(prev.get("roster") or []) - set(snap_now["roster"])
        if added or dropped:
            changes.append({"icon": "🔄", "text": "Roster: " + ", ".join([f"+{x}" for x in sorted(added)] + [f"-{x}" for x in sorted(dropped)])})
        nt = [t for t in snap_now["trades"] if t not in (prev.get("trades") or [])]
        if nt:
            changes.append({"icon": "🤝", "text": f"New trade idea: {nt[0]}"})
        nc = [c for c in snap_now["claims"] if c not in (prev.get("claims") or [])]
        if nc:
            changes.append({"icon": "📥", "text": f"New waiver claim to make: {', '.join(nc[:3])}"})
        threat = max((t for t in IDS if t != ME), key=lambda t: snap_now["rank"][str(t)])
        pt_ = (prev.get("rank") or {}).get(str(threat))
        if pt_ is not None and abs(snap_now["rank"][str(threat)] - pt_) >= 1.5:
            changes.append({"icon": "👀", "text": f"Biggest rival {TNAME[threat]}: {pt_}% → {snap_now['rank'][str(threat)]}% to win it all"})
        changes = {"since_hrs": hrs, "items": changes}
    else:
        changes = {"since_hrs": None, "items": []}
except Exception as ex_:
    print("changes failed", ex_); changes = {"since_hrs": None, "items": []}
latest = {"scoring": {k: v for k, v in (SET.get("scoring") or {}).items() if v}, "live": live_out, "season_odds": season_odds, "changes": changes, "summary": summary, "teams": team_cards, "league": league, "trades": trades, "blocks": blocks, "stream_plan": stream_plan, "waivers": waivers, "rankings": ranks, "bubble": bubble, "schedule": schedule, "breakouts": breakouts, "tossups": tossups, "todo": todo,
          "my_players": my_players, "tester": tester}
PO_STARTERS = {x["player"] for w in (SEMI, FINAL) for x in lineup(ROSTER[ME], w, detail=True)[1]}


def verdict(n, p, pr):
    """Plain-English call + the 3-6 reasons that matter most."""
    R = []
    tr, lk = pr.get("trend"), pr.get("fpoe")
    if tr and tr >= 1.12: R.append(("📈", f"Usage is up {round((tr - 1) * 100)}% over his last 3 games ({pr.get('opp_g3')} touches+targets a game)."))
    if tr and tr <= 0.88: R.append(("📉", f"Usage is down {round((1 - tr) * 100)}% over his last 3 games."))
    _ul = [x for x in (USAGE.get(norm(n)) or {}).get("weeks", []) if x["w"] < CUR and x.get("snap") is not None]
    if p["pos"] in ("WR", "TE") and _ul and (_ul[-1]["snap"] or 0) >= 60 and (pr.get("tsh") or 0) >= 18:
        R.append(("🎯", f"Usage tier: on the field for {round(_ul[-1]['snap'])}% of snaps last game with {round(pr['tsh'])}% of the targets this year. Guys like that tend to outscore their projection."))
    if n in USAGE_ADJ and abs(USAGE_ADJ[n][1] - USAGE_ADJ[n][0]) >= 0.8:
        b_, a_ = USAGE_ADJ[n]; R.append(("📊", f"Snap share and target share {'bump him up' if a_ > b_ else 'pull him down'}: {b_} → {a_} a game before matchups."))
    if lk is not None and lk >= 2.5: R.append(("🍀", f"Running hot: scoring {lk} more a game than his usage says he should. Expect a little cool-down."))
    if lk is not None and lk <= -2.5: R.append(("🔄", f"Unlucky so far: scoring {abs(lk)} less a game than his usage says. Due to bounce back."))
    po = [(s_["opp"], s_["rank"]) for s_ in pr.get("schedule", []) if s_["w"] in (SEMI, FINAL)]
    if pr.get("sos_po_label") == "Easy": R.append(("🟢", "Soft playoff matchups: " + " and ".join(o for o, _ in po) + "."))
    if pr.get("sos_po_label") == "Tough": R.append(("🔴", "Tough playoff matchups: " + " and ".join(o for o, _ in po) + "."))
    if pr.get("sos_ros_label") == "Easy" and pr.get("sos_po_label") != "Easy": R.append(("🟢", "Easy schedule the rest of the regular season."))
    qs = [V[n]["q"][w] for w in (SEMI, FINAL) if opp(p, w)]
    if qs and min(qs) < 0.95: R.append(("🚑", f"Only about {round(100 * sum(qs) / len(qs))}% likely to play in the playoffs."))
    if any(not opp(p, w) for w in (SEMI, FINAL)): R.append(("💤", "Has a bye during the fantasy playoffs."))
    dep = pr.get("depth") or {}
    if n in AUTO_WHY and n not in MANUAL:
        a_ = AVAIL[n]; R.append(("🩺", AUTO_WHY[n] + " Chance to play: " + ", ".join(f"Wk {w} {round(100 * float(a_[str(w)]))}%" for w in WKS if w >= CUR and float(a_.get(str(w), 0)) > 0)[:120] + "."))
    if n in ROLE and n not in FILLIN and abs(ROLE[n]["avg"] - p["avg"]) >= 1.5:
        ro = ROLE[n]; R.append(("📈" if ro["dir"] == "up" else "📉", f"His role changed in Wk {ro['since']} (snaps {ro['snap_before']}% → {ro['snap_after']}%). Since then: {ro['pts_avg']} pts a game, usage worth {ro['xfp_avg']}. We judge him on the new role ({ro['avg']}) instead of his season average ({p['avg']})."))
    if n in HURT_LAST:
        hw_, hs_, hm_ = HURT_LAST[n]; R.append(("🤕", f"Only played {hs_}% of snaps in Wk {hw_} (usually {hm_}%). Guys who leave early tend to stay banged up, so his next game is projected about 23% lower."))
    if n in QBSTART:
        R.append(("🔄", f"Judged only on games he actually started at QB ({QBSTART[n]} pts a game), not his backup snaps."))
    tq_ = TEAM_QB.get(p["nfl"])
    if p["pos"] in ("WR", "TE") and tq_ and tq_[0] in V and V[tq_[0]]["q"].get(CUR, 1) < 0.75:
        _gone = max(V[tq_[0]]["q"].values() or [0]) == 0
        _bk = NOW_QB.get(p["nfl"]) if NOW_QB.get(p["nfl"]) != tq_[0] else None
        R.append(("🧢", (f"{tq_[0]} is out for the season" if _gone else f"{tq_[0]} might not start at QB") + (f", so {_bk} is throwing to him" if _bk else "") + ". WR/TEs score about 14% less with a backup, and most of his numbers came with the starter, so we knock his projection down."))
    if n in FILLIN:
        fi = FILLIN[n]
        R.append(("🔁", f"Most of his points came in Weeks {', '.join(map(str, fi['out_weeks']))} while {fi['starter']} was out. {fi['starter']} is back, so he's valued as a backup now" + (f" ({fi['with_pg']:.1f} pts a game when they both played)." if fi["with_pg"] is not None else " (he's barely played with him back).")))
    if dep.get("rank", 1) > 1 and p["pos"] != "QB" and p.get("inj") not in ("OUT", "INJURY_RESERVE"): R.append(("🪜", f"Listed {dep['pos']}{dep['rank']} on the depth chart."))
    rz = (pr.get("rz_tgt") or 0) + (pr.get("rz_car") or 0)
    if pr.get("games") and rz / pr["games"] >= 2.2: R.append(("🎯", f"Big red zone role: {rz} red zone chances in {pr['games']} games."))
    if (pr.get("snap3") or 0) >= 85 and p["pos"] != "QB": R.append(("🔒", f"Every-down guy: on the field for {pr['snap3']}% of snaps lately."))
    if pr.get("boom", 0) >= 40: R.append(("💥", f"Boom machine: 20+ points in {pr['boom']}% of his games."))
    if pr.get("bust", 0) >= 40: R.append(("🎲", f"Risky: under 8 points in {pr['bust']}% of his games."))
    if (p.get("own_chg") or 0) >= 5: R.append(("🔥", f"Getting picked up fast ({p['own_chg']:+}% rostered this week)."))
    v, mv = pr.get("value") or 0, pr.get("my_value") or 0
    mine_, fa_ = p["t"] == ME, p["t"] == 0
    if mine_:
        starts = n in PO_STARTERS
        if starts and n in CORE: call, line = "KEEP", "Core piece of your playoff lineup. Not going anywhere."
        elif starts: call, line = "KEEP", "Starts for you in the playoffs. Only move him for a clear upgrade at his spot."
        elif v >= 25: call, line = "SELL", "Not in your best playoff lineup, but the league still values him. Use him as a trade chip."
        elif ros_pg(n) < 6 and n not in BACK: call, line = "DROP", "Not helping you. His roster spot could be a waiver add."
        else: call, line = "HOLD", "Bench depth. Fine to keep as injury insurance."
    elif fa_:
        call, line = ("ADD", "Worth a waiver claim for your roster.") if mv >= 15 or ros_pg(n) >= 9 else ("PASS", "Not worth a roster spot right now.")
    else:
        if mv >= 45 and v <= mv + 5: call, line = "BUY", "Would help your playoff lineup and the price shouldn't be crazy."
        elif mv >= 45: call, line = "PRICEY", "Would help you, but his team will value him high."
        else: call, line = "PASS", "Wouldn't move the needle much for your title odds."
    return call, line, [{"icon": a, "text": b} for a, b in R[:6]]


cards = {}
for n, p in P.items():
    if p["pos"] not in SKILL or not (p["t"] or ros(n) > 20):
        continue
    pr = dict(PROF.get(n, {}))
    pr.update(name=n, pos=p["pos"], owner=TNAME.get(p["t"], "Free agent"), mine=p["t"] == ME, avg=p["avg"], recent=V[n]["recent"], value_used=V[n]["base"],
              ros_ppg=round(ros_pg(n), 1), playoff_pts=round(po_pts(n), 1), reg_pts=round(reg_pts(n), 1),
              weekly=[{"w": w, "ev": round(ev(n, w), 1), "if_active": round(V[n]["v"][w], 1), "chance": V[n]["q"][w]} for w in WKS],
              espn_pts={k: v for k, v in sorted(p["wk"].items(), key=lambda kv: int(kv[0]))})
    pr["verdict"], pr["verdict_line"], pr["reasons"] = verdict(n, p, pr)
    cards[n] = pr
(OUT / "players.json").write_text(json.dumps(cards, separators=(",", ":")))
(OUT / "latest.json").write_text(json.dumps(latest, separators=(",", ":")))
hist_p.write_text(json.dumps(hist, separators=(",", ":")))
print(f"done in {time.time() - t0:.1f}s: title {r1(ch)}%, {len(trades)} trades, {len(waivers)} waivers, {len(ranks)} ranked, {len(changes)} changes")

# keep the league picker / "other leagues" strip in sync even when only this league reran
_li = ROOT / "docs" / "data" / "leagues.json"
if _li.exists():
    try:
        _idx = json.loads(_li.read_text())
        for _l in _idx.get("leagues", []):
            if str(_l.get("id")) == str(LID):
                _l.update({"champ_pct": summary["kpis"]["ch"], "week": CUR, "at": summary["at"], "todo": todo[:4]})
        _li.write_text(json.dumps(_idx, indent=1))
    except Exception as _e:
        print("leagues.json sync skipped:", _e)
