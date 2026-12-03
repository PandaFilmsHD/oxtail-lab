"""Line movement test: Kalshi total line 1-2 days out vs 3-24h out, in forecast-bad games. Does the under edge survive after the line drops?
python -I drift.py"""
import pandas as pd, numpy as np, json, pathlib
HERE = pathlib.Path("/home/claude/oxtail-lab/research/wx_score")
B = pd.read_csv(HERE / "mkt_bets.csv.gz")
t = B[(B.mkt == "total") & (B.side == "under") & (B.rung == 3)]
a = t[t.when == "d1_2"].drop_duplicates("gid").set_index("gid"); b = t[t.when == "h3_24"].drop_duplicates("gid").set_index("gid")
j = a[["kal_line", "f_bad", "f_normal", "f_rain", "pnl", "stake"]].join(b[["kal_line", "f_bad", "pnl", "stake"]], rsuffix="_late", how="inner")
j["move"] = j.kal_line_late - j.kal_line
out = {}
for g in ["f_bad", "f_normal", "f_rain"]:
    z = j[j[g]]
    out[g] = {"n": len(z), "avg_move": round(z.move.mean(), 2), "share_down>=1.5": round((z.move <= -1.5).mean(), 2)}
    for lab, m in (("dropped>=1.5", z.move <= -1.5), ("flat(-1..+1)", z.move.abs() <= 1), ("rose>=1.5", z.move >= 1.5)):
        zz = z[m]
        if len(zz) >= 5:
            out[f"{g}|{lab}"] = {"n": len(zz), "roi_early(d1_2)": round(100 * zz.pnl.sum() / zz.stake.sum(), 1), "roi_late(h3_24)": round(100 * zz.pnl_late.sum() / zz.stake_late.sum(), 1)}
json.dump(out, open(HERE / "drift.json", "w"), indent=1)
for k, v in out.items(): print(k, v)
