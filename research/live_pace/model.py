"""Pace / flow adjustment for live NFL game totals, proposed for scripts/live_kalshi.py.

How it plugs in (no change made to live_kalshi.py; this is the proposal):

    from research.live_pace.model import PaceModel
    PM = PaceModel()                                   # reads research/live_pace/coefs.json
    rh, ra = team_rem(g, f, imp_h, imp_a)              # existing sims (pregame pace)
    k = PM.total_mult(box)                             # box = live box-score dict, see total_mult()
    rh, ra = rh * k, ra * k                            # scale the rest-of-game points

`k` is a multiplier on the rest-of-game points that team_rem already simulates. It is clipped to
the range seen in training so a weird box score can never move the forecast much.

Everything the shipped ("live") variant needs is in the ESPN summary box score:
  score, clock, offensive plays, total yards, turnovers, sacks taken (both teams),
  plus the pregame total/spread already in props_lab.json, and roof / wind / rain.
"""
import json, math
from pathlib import Path
import numpy as np

HERE = Path(__file__).resolve().parent

# feature names, in order, per variant. "live" only uses what ESPN's box score gives during a game.
FEATS = {
    "live": ["pts_vs_exp", "plays_pm", "ypp", "turnovers", "sacks", "abs_margin", "total_line", "abs_spread", "indoor", "wind", "rain"],
    "full": ["pts_vs_exp", "plays_pm", "ypp", "epa_pp", "succ", "turnovers", "sacks", "rz_trips", "short_field_pts", "nonoff_td",
             "abs_margin", "total_line", "abs_spread", "indoor", "wind", "rain"],
}
MARGIN_FEATS = ["margin", "spread", "ypp_diff", "epa_pp_diff", "succ_diff", "to_diff", "sacks_diff", "plays_diff", "rz_diff", "sf_diff", "nonoff_diff"]
MARGIN_LIVE = ["margin", "spread", "ypp_diff", "to_diff", "sacks_diff", "plays_diff"]


def _a(x):
    return np.asarray(x, dtype=float)


def total_features(d, variant="live"):
    """d: dict (scalars or arrays) with keys
         hs, as_ (score), secs_left, total_line, spread_line,
         h_plays, a_plays, h_yds, a_yds, h_to, a_to, h_sacks, a_sacks,
         (full only) h_epa, a_epa, h_succ, a_succ, h_rz, a_rz, h_sfpts, a_sfpts, h_nonoff_td, a_nonoff_td,
         indoor (0/1), wind (mph), rain (0/1)
       Plays = offensive snaps (runs + dropbacks, no kneels/spikes). Sacks = sacks taken by each offense.
       Returns feature matrix in the order FEATS[variant]."""
    f = _a(d["secs_left"]) / 3600.0
    el = np.maximum(1 - f, 1 / 60)
    pts = _a(d["hs"]) + _a(d["as_"])
    plays = _a(d["h_plays"]) + _a(d["a_plays"])
    pl = np.maximum(plays, 1)
    out = {
        "pts_vs_exp": (pts - _a(d["total_line"]) * el) / 7.0,                 # TDs ahead of / behind pregame pace
        "plays_pm": plays / (el * 60) - 2.05,                                 # combined snaps per game-minute (league avg ~2.05)
        "ypp": ((_a(d["h_yds"]) + _a(d["a_yds"])) / pl - 5.3) * np.minimum(1, plays / 40),   # shrunk when few plays
        "turnovers": _a(d["h_to"]) + _a(d["a_to"]),
        "sacks": _a(d["h_sacks"]) + _a(d["a_sacks"]),
        "abs_margin": np.minimum(np.abs(_a(d["hs"]) - _a(d["as_"])), 28) / 7.0,
        "total_line": (_a(d["total_line"]) - 44.5) / 7.0,
        "abs_spread": np.abs(_a(d["spread_line"])) / 7.0,
        "indoor": _a(d["indoor"]),
        "wind": np.minimum(_a(d["wind"]), 30) / 10.0,
        "rain": _a(d["rain"]),
    }
    if variant == "full":
        out["epa_pp"] = ((_a(d["h_epa"]) + _a(d["a_epa"])) / pl) * np.minimum(1, plays / 40)
        out["succ"] = ((_a(d["h_succ"]) + _a(d["a_succ"])) / pl - 0.45) * np.minimum(1, plays / 40)
        out["rz_trips"] = _a(d["h_rz"]) + _a(d["a_rz"]) - 3.3 * el            # vs ~3.3 trips a game
        out["short_field_pts"] = (_a(d["h_sfpts"]) + _a(d["a_sfpts"])) / 7.0
        out["nonoff_td"] = _a(d["h_nonoff_td"]) + _a(d["a_nonoff_td"])
    return np.column_stack([np.broadcast_to(out[k], np.shape(f) or (1,)) for k in FEATS[variant]])


def margin_features(d, live=True):
    """home-minus-away flow features for the rest-of-game margin model."""
    f = _a(d["secs_left"]) / 3600.0
    el = np.maximum(1 - f, 1 / 60)
    hp, ap = np.maximum(_a(d["h_plays"]), 1), np.maximum(_a(d["a_plays"]), 1)
    sh = np.minimum(1, (hp + ap) / 40)
    out = {
        "margin": np.clip(_a(d["hs"]) - _a(d["as_"]), -28, 28) / 7.0,
        "spread": _a(d["spread_line"]) / 7.0,
        "ypp_diff": (_a(d["h_yds"]) / hp - _a(d["a_yds"]) / ap) * sh,
        "to_diff": _a(d["h_to"]) - _a(d["a_to"]),
        "sacks_diff": _a(d["h_sacks"]) - _a(d["a_sacks"]),
        "plays_diff": (_a(d["h_plays"]) - _a(d["a_plays"])) / 10.0,
    }
    if not live:
        out["epa_pp_diff"] = (_a(d["h_epa"]) / hp - _a(d["a_epa"]) / ap) * sh
        out["succ_diff"] = (_a(d["h_succ"]) / hp - _a(d["a_succ"]) / ap) * sh
        out["rz_diff"] = _a(d["h_rz"]) - _a(d["a_rz"])
        out["sf_diff"] = (_a(d["h_sfpts"]) - _a(d["a_sfpts"])) / 7.0
        out["nonoff_diff"] = _a(d["h_nonoff_td"]) - _a(d["a_nonoff_td"])
    names = MARGIN_LIVE if live else MARGIN_FEATS
    return np.column_stack([np.broadcast_to(out[k], np.shape(f) or (1,)) for k in names])


class PaceModel:
    def __init__(self, path=HERE / "coefs.json"):
        self.C = json.loads(Path(path).read_text())

    def _near(self, block, secs_left):
        keys = sorted(int(k) for k in block)
        return block[str(min(keys, key=lambda t: abs(t - secs_left)))]

    def total_mult(self, box):
        """multiplier for team_rem's rest-of-game points. box: dict as in total_features (variant 'live')."""
        c = self._near(self.C["total"]["live"], box["secs_left"])
        x = (total_features(box, "live")[0] - np.array(c["mean"])) / np.array(c["sd"])
        k = math.exp(c["icpt"] + float(np.array(c["coef"]) @ x))
        return float(min(max(k, c["clip"][0]), c["clip"][1]))

    def margin_shift(self, box):
        """points to add to the home team's rest-of-game margin (home minus away) on top of team_rem."""
        c = self._near(self.C["margin"]["live"], box["secs_left"])
        x = (margin_features(box, True)[0] - np.array(c["mean"])) / np.array(c["sd"])
        s = c["icpt"] + float(np.array(c["coef"]) @ x)
        return float(min(max(s, c["clip"][0]), c["clip"][1]))


def player_mult(stat, position, secs_left, so_far, uses, epa, base, base_uses, team_plays, team_yds, team_pass, team_implied,
                path=HERE / "coefs_players.json"):
    """multiplier on live_kalshi.player_p's mean for rest-of-game yards (stat: pass_yds / rush_yds / rec_yds).
    uses = attempts (pass) / carries (rush) / targets (rec) so far; base, base_uses = his normal per-game yards and uses;
    team_* = his team's offensive plays, yards and dropbacks so far; team_implied = his team's pregame implied points.
    Tested only as a forecast: against Kalshi it did NOT make money (see REPORT.md), so do not use it to fire bets."""
    C_ = json.loads(Path(path).read_text())[stat]["thru2025"]
    c = C_[str(min((2700, 1800, 900), key=lambda t: abs(t - secs_left)))]
    el = 1 - secs_left / 3600
    bu = max(base_uses, 0.3); ypu = base / bu
    fe = {"usage_vs_norm": math.log((uses + 1) / (bu * el + 1)), "yds_per_use_vs_norm": ((so_far + 4 * ypu) / (uses + 4)) / max(ypu, 0.5) - 1,
          "epa_per_use": epa / (uses + 3), "team_plays_pm": team_plays / (el * 60) - 1.03,
          "team_ypp": (team_yds / max(team_plays, 1) - 5.3) * min(1, team_plays / 20),
          "team_pass_rate": (team_pass / max(team_plays, 1) - 0.6) * min(1, team_plays / 20), "team_implied": (team_implied - 22) / 7,
          "is_QB": float(position == "QB"), "is_WR": float(position == "WR"), "is_TE": float(position == "TE"), "is_RB": float(position == "RB")}
    x = (np.array([fe[k] for k in c["feats"]]) - np.array(c["mean"])) / np.array(c["sd"])
    return float(min(max(math.exp(c["icpt"] + float(np.array(c["coef"]) @ x)), c["clip"][0]), c["clip"][1]))
