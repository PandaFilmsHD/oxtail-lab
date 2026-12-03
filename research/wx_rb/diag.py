"""Why do bell-cow RB rush-yds unders win in forecast-rain games on Kalshi? Compare the 50c line and the actual result to the player's
season-to-date average (prior weeks only), rain vs normal.  python -I research/wx_rb/diag.py
"""
import pathlib, sys
import numpy as np, pandas as pd
HERE = pathlib.Path(__file__).parent; ROOT = HERE.parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import kalshi_backtest as kb
RP = pathlib.Path("/home/claude/rpdata")
B = pd.read_csv(HERE / "rb_bets.csv.gz")
S = pd.concat([pd.read_csv(RP / "sp" / f"w_{y}.csv", usecols=["player_display_name", "position", "season", "week", "carries", "rushing_yards", "receiving_yards", "receptions"], low_memory=False) for y in (2025, 2026)])
S = S[S.position == "RB"].copy(); S["k"] = S.player_display_name.astype(str).map(kb.key); S = S.sort_values(["k", "season", "week"])
g = S.groupby(["k", "season"])
for c in ["rushing_yards", "receiving_yards", "receptions", "carries"]:
    S["e_" + c] = g[c].transform(lambda s: s.shift().expanding().mean())
for st, col in [("rush_yds", "rushing_yards"), ("rec_yds", "receiving_yards"), ("rec", "receptions")]:
    z = B[(B.st == st) & (B.when == "h3_24") & (B.tgt == 0.5) & (B.side == "under")].merge(S[["k", "season", "week", col, "e_" + col, "carries", "e_carries"]], on=["k", "season", "week"], how="left")
    z = z[z["e_" + col] > 0]
    for wx in ["f_normal", "f_rain"]:
        for role in [True, False]:
            q = z[z[wx] & (z.bellcow == role)]
            if len(q) < 5:
                continue
            print(f"{st:8s} {wx:8s} bellcow={role!s:5s} n={len(q):3d}  line/avg={np.median(q.strike / q['e_' + col]):.3f}  actual/avg(sum)={q[col].sum() / q['e_' + col].sum():.3f}"
                  f"  carries/avg={q.carries.sum() / q.e_carries.sum():.3f}  under win={100 * (q.pay > 0.5).mean():.0f}%")
