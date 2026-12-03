"""print hist.json rows: python -I show.py <sub-regex> <stat-regex> <grp-regex>"""
import json, re, sys, pathlib
H = json.load(open(pathlib.Path(__file__).parent / "hist.json"))
a = sys.argv[1:] + [".*"] * 3
for k, v in H.items():
    s, st, g = k.split("|")
    if re.fullmatch(a[0], s) and re.fullmatch(a[1], st) and re.fullmatch(a[2], g):
        sig = "*" if v["lo"] > 0 or v["hi"] < 0 else " "
        print(f"{s:22s} {st:16s} {g:14s} {v['eff']:+6.1f} [{v['lo']:+6.1f},{v['hi']:+6.1f}]{sig} g={v['games']:4d} n={v['rows']:5d} {v.get('era','')} {v.get('under_w_n','')}")
