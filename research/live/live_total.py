"""Live total sim: remaining points drawn from real games' final-total deviations (2006-25), scaled to time left.
usage: python research/live/live_total.py HOME AWAY score_now secs_left"""
import json, sys, math, pathlib
import numpy as np
ROOT = pathlib.Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))
import props_lab as PL
home, away, now_pts, secs = sys.argv[1], sys.argv[2], float(sys.argv[3]), float(sys.argv[4])
P = json.loads((ROOT / "docs/data/props_lab.json").read_text())
g = [x for x in P["games"] if x["home"] == home and x["away"] == away][0]
DIST = json.loads((ROOT / "data/prop_dists.json").read_text())
resid = np.array(DIST["_game_resid"], float)
pool = np.array(DIST.get("_game_pool") or [r + [0, 0] for r in DIST["_game_resid"]], float)
rng = np.random.default_rng(13)
N = 50000
shift = g["sim"]["fair_total"] - g["total"]          # model's pregame weather/angle shift
mar, tot = PL.sample_game(g["spread"], g["total"], resid, pool, rng, N, t_shift=shift)
f = secs / 3600
# remaining = pregame-shaped total scaled by time left; spread of outcomes scales with sqrt(time)
mu = np.mean(tot)
rem = mu * f + (tot - mu) * math.sqrt(f)
final = now_pts + np.maximum(rem, 0)
print(json.dumps({"pregame_line": g["total"], "model_fair": round(float(mu), 1), "frac_left": round(f, 3),
                  "final_avg": round(float(final.mean()), 1),
                  "under": {L: round(float((final < L).mean()) * 100, 1) for L in [x + 0.5 for x in range(30, 60)]}}))
