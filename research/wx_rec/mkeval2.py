"""Targeted market checks: rungs (50/60/75/85c), anytime-TD NO by role, wider forecast filters, normal-weather baselines.  python -I mkeval2.py"""
import pathlib, sys
sys.path.insert(0, str(pathlib.Path(__file__).parent))
import numpy as np, pandas as pd
from mkeval import Q, run, line
fsnow = (Q.f_sn.fillna(0) > 0.3) | (Q.f_t.fillna(60) <= 33)
Q["f_bad40"] = ((Q.f_pp.fillna(0) >= 40) | (Q.f_w.fillna(0) >= 15)) & ~fsnow
Q["f_pp40"] = (Q.f_pp.fillna(0) >= 40) & ~fsnow
Q["all"] = True
dog = lambda z: z.r_fav <= -3
deep = lambda z: z.r_adot >= 12
rook = lambda z: z.r_rookie == True
if __name__ == "__main__":
    print("### rung ladder: unders WR2+WR3 / TE1 / RB / WR1, rec yds + catches")
    for wx in ["f_rain", "f70", "f_pp40", "f_normal", "all"]:
        for when in ["h3_24", "d1_2"]:
            for roles in (["WR1"], ["WR2", "WR3"], ["TE1"], ["RB"]):
                for tgt in [0.5, 0.6, 0.75, 0.85]:
                    line(f"{wx} {when} recyds+rec {'+'.join(roles)} under@{tgt}", run(["rec_yds", "rec"], roles, "under", tgt, wx, when))
    print("### anytime TD NO (2025 only) by role")
    for wx in ["f_rain", "f_pp40", "rain", "f_normal", "all"]:
        for when in ["h3_24", "kick", "d1_2"]:
            for roles in (["WR1"], ["WR2", "WR3"], ["TE1", "TE2"], ["RB"]):
                line(f"{wx} {when} TD-NO {'+'.join(roles)}", run("td", roles, "under", 0.6, wx, when))
    print("### subgroups (unders @0.6, rec yds + catches)")
    for wx in ["f_rain", "f_pp40", "f_normal"]:
        for when in ["h3_24", "d1_2"]:
            for nm, ex in [("dog3", dog), ("adot12", deep), ("rookie", rook)]:
                line(f"{wx} {when} WR {nm} under@0.6", run(["rec_yds", "rec"], ["WR1", "WR2", "WR3"], "under", 0.6, wx, when, ex))
    print("### wind / cold")
    for wx in ["f_wind15", "f_cold", "f_snow"]:
        for when in ["h3_24", "d1_2"]:
            for roles in (["WR1"], ["WR2", "WR3"], ["TE1"]):
                for side in ["under", "over"]:
                    line(f"{wx} {when} recyds+rec {'+'.join(roles)} {side}@0.6", run(["rec_yds", "rec"], roles, side, 0.6, wx, when))
