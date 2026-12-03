"""Kalshi 2025-26 context/market tests on kal_rows.csv.gz.  python -I research/wx_ctx/kal_ctx.py > research/wx_ctx/kal_ctx.txt
Base rule = outdoor, forecast at that lead not snow and (wind >= 10 or rain prob >= 40), buy NO on rung ~+3 above the 50c line, NO cost 0.40-0.75.
ROI = pnl / stake with taker fee; CI by bootstrap over games; halves = 2025 season vs 2026 season.
"""
import json, numpy as np, pandas as pd
R = "/home/claude/oxtail-lab/research/wx_ctx/"
rng = np.random.default_rng(11)
D = pd.read_csv(R + "kal_rows.csv.gz")
D = D[D.outdoor]
D["qual"] = (D.f_snow != True) & ((D.f_wind.fillna(0) >= 10) | (D.f_rain.fillna(0) >= 40)) & D.f_wind.notna()
D["f_rainq"] = D.f_rain.fillna(0) >= 40; D["f_windq"] = D.f_wind.fillna(0) >= 10
HR = D.home.isin(["CLE", "BUF", "CHI", "NE", "PIT", "NYG", "NYJ"])
DOMES = {"ARI", "ATL", "DAL", "DET", "HOU", "IND", "LV", "LA", "LAC", "MIN", "NO"}
D["windy_park"] = HR; D["away_dome"] = D.away.isin(DOMES); D["late"] = D.week >= 9
D["away_soft"] = D.away.isin(DOMES | {"MIA", "TB", "JAX", "SF", "CAR"})
OUT = {}


def st(z, name, show=True):
    if len(z) == 0:
        OUT[name] = {"n": 0}; return
    g = z.groupby("e")[["pnl", "cost"]].sum()
    roi = 100 * g.pnl.sum() / g.cost.sum()
    bs = [100 * g.pnl.values[i].sum() / g.cost.values[i].sum() for i in (rng.integers(0, len(g), len(g)) for _ in range(1000))] if len(g) > 2 else [roi]
    h = {s: round(100 * z[z.season == s].pnl.sum() / max(z[z.season == s].cost.sum(), 1e-9), 1) for s in (2025, 2026)}
    nh = {s: int((z.season == s).sum()) for s in (2025, 2026)}
    OUT[name] = r = {"n": len(z), "win": round(100 * z.win.mean(), 1), "px": round(z.c.mean(), 3), "roi": round(roi, 1),
                     "ci": [round(np.percentile(bs, 2.5), 1), round(np.percentile(bs, 97.5), 1)], "h2025": h[2025], "h2026": h[2026], "n25": nh[2025], "n26": nh[2026]}
    if show: print(f"{name:58s} n={r['n']:4d} win={r['win']:5.1f} px={r['px']:.2f} ROI={r['roi']:+6.1f} ci=[{r['ci'][0]:+.0f},{r['ci'][1]:+.0f}] 25={h[2025]:+.0f}(n{nh[2025]}) 26={h[2026]:+.0f}(n{nh[2026]})")


def base(L=48, off=3, side="no", lo=0.40, hi=0.75, q=True):
    z = D[(D.L == L) & (D.off == off) & (D.side == side) & (D.c >= lo) & (D.c <= hi)]
    return z[z.qual] if q else z


print("== replicate base rule by lead ==")
for L in (144, 120, 96, 72, 48, 24, 12, 6, 2, 1):
    st(base(L), f"base L={L}")
print("\n== rung choice (no price band, NO side), qual games ==")
for L in (72, 48, 24, 6):
    for off in (0, 1.5, 3, 4.5, 6, 10):
        st(base(L, off, lo=0.05, hi=0.95), f"rung +{off} L={L}")
print("\n== same rungs, NON-qual outdoor games (control) ==")
for off in (0, 3, 6, 10):
    st(base(48, off, lo=0.05, hi=0.95, q=False).query("~qual"), f"nonqual rung +{off} L=48")

print("\n== context splits, base L=48 +3 ==")
b = base(48)
for c in ["away_dome", "away_soft", "windy_park", "late", "f_rainq", "f_windq"]:
    st(b[b[c]], f"{c}=1"); st(b[~b[c]], f"{c}=0")
st(b[b.f_rainq & ~b.f_windq], "rain only"); st(b[b.f_windq & ~b.f_rainq], "wind only"); st(b[b.f_windq & b.f_rainq], "rain+wind")
st(b[b.f_wind >= 15], "wind15+"); st(b[(b.f_wind >= 12)], "wind12+"); st(b[(b.f_wind >= 10) & (b.f_wind < 12) & ~b.f_rainq], "wind 10-12 only")
st(b[b.f_rain >= 70], "rain70+"); st(b[(b.f_rain >= 40) & (b.f_rain < 70)], "rain40-69")
st(b[b.line >= 46], "line>=46"); st(b[b.line <= 41.5], "line<=41.5"); st(b[(b.line > 41.5) & (b.line < 46)], "line 42-45.5")
st(b[b.book_spread.abs() >= 7], "spread7+"); st(b[b.book_spread.abs() < 7], "spread<7")
st(b[b.fc_temp1 < 45], "fc temp<45"); st(b[b.fc_temp1 >= 45], "fc temp>=45")
st(b[(b.fc_temp1 < 45) & b.f_rainq], "cold rain (<45F, rain40+)")
pt = (b.weekday != "Sunday") | (b.gametime.fillna("13:00") >= "19:00"); st(b[pt], "primetime"); st(b[~pt], "sunday day")

print("\n== line movement before the bet (L=48 bet; move = line at 48h - line at 144/120/96h) ==")
ln = D[(D.side == "no") & (D.off == 0)].pivot_table(index="e", columns="L", values="line", aggfunc="first")
early = ln[[c for c in (144, 120, 96) if c in ln]].bfill(axis=1).iloc[:, 0]
mv = (ln[48] - early).rename("mv48")
b2 = b.join(mv, on="e")
st(b2[b2.mv48 <= -2], "line already fell 2+"); st(b2[(b2.mv48 > -2) & (b2.mv48 < 0)], "fell 0.5-1.5"); st(b2[b2.mv48 >= 0], "no fall / up")
st(b2[b2.mv48.isna()], "no early line")
for L in (24,):
    bb = base(L).join((ln[L] - early).rename("mv"), on="e")
    st(bb[bb.mv <= -2], f"L={L} line already fell 2+"); st(bb[bb.mv > -2], f"L={L} fell <2")
print("\n== later line move after the bet: does the market keep moving down? (qual games, line L48 -> L1) ==")
q48 = D[(D.L == 48) & (D.off == 0) & (D.side == "no")].set_index("e")
mvk = (ln[1] - ln[48]).dropna()
for nm, msk in [("qual", q48.qual), ("nonqual", ~q48.qual)]:
    ee = q48[msk].index.intersection(mvk.index)
    print(f"  {nm}: n={len(ee)} mean line move 48h->1h = {mvk[ee].mean():+.2f}  share fell 1+ = {100*(mvk[ee]<=-1).mean():.0f}%  rose 1+ = {100*(mvk[ee]>=1).mean():.0f}%")
print("\n== Kalshi line vs book closing total (gap = Kalshi 50c line at L - book close) ==")
for L in (48, 24):
    bb = base(L); gap = bb.line - bb.book_total
    st(bb[gap >= 1], f"L={L} Kalshi line >= book+1"); st(bb[gap.abs() < 1], f"L={L} Kalshi ~ book"); st(bb[gap <= -1], f"L={L} Kalshi line <= book-1")

print("\n== forecast clears: qualified at 3-4d but NOT at 1d ==")
qd = D[(D.side == "no") & (D.off == 0)].pivot_table(index="e", columns="L", values="qual", aggfunc="first")
cleared = qd.index[((qd.get(72) == True) | (qd.get(96) == True)) & (qd.get(24) == False)]
stayed = qd.index[((qd.get(72) == True) | (qd.get(96) == True)) & (qd.get(24) == True)]
for side, off in [("yes", 0), ("no", 0), ("no", 3)]:
    for L in (24, 6, 1):
        z = D[(D.L == L) & (D.side == side) & (D.off == off) & D.e.isin(cleared) & (D.c >= 0.3) & (D.c <= 0.75)]
        st(z, f"cleared: {side} off{off} at L={L}")
print("  line move 96/72h -> 24h in cleared games:", round((ln.loc[ln.index.intersection(cleared), 24] - ln.loc[ln.index.intersection(cleared), [72, 96]].mean(axis=1)).mean(), 2),
      " stayed:", round((ln.loc[ln.index.intersection(stayed), 24] - ln.loc[ln.index.intersection(stayed), [72, 96]].mean(axis=1)).mean(), 2))
# forecast arrives late: not qualified at 3-4d, qualified at 1d
late_q = qd.index[(qd.get(72) == False) & (qd.get(96) != True) & (qd.get(24) == True)]
st(base(24)[base(24).e.isin(late_q)], "late-arriving weather (no at 3d, yes at 1d) L=24")
st(base(24)[base(24).e.isin(stayed)], "persistent weather (yes at 3-4d and 1d) L=24")

print("\n== measured outcome splits of the base bets (diagnostic, hindsight) ==")
st(b[b.m_precip_mm >= 1], "measured rain >=1mm"); st(b[(b.m_precip_mm < 1) & (b.m_wind < 10)], "measured calm+dry (forecast bust)")

print("\n== in-game: live under at 50c line, kick+1h / +2h, by MEASURED weather (known at that time) ==")
for L in (-1, -2):
    z = D[(D.L == L) & (D.side == "no") & (D.off == 0)]
    st(z[(z.m_precip_mm >= 1) & ~(z.m_snow_cm >= 0.5)], f"live L={L} raining"); st(z[(z.m_wind >= 12)], f"live L={L} windy 12+")
    st(z[(z.m_precip_mm < 0.3) & (z.m_wind < 10)], f"live L={L} normal"); st(z[z.qual], f"live L={L} forecast-qual")
    st(z[(z.m_snow_cm >= 0.5)], f"live L={L} snow")
print("\n== snow: OVER at line (YES off0) L=48/24 with snow forecast ==")
for L in (48, 24):
    z = D[(D.L == L) & (D.side == "yes") & (D.off == 0) & (D.f_snow == True)]
    st(z, f"snow fc over L={L}")
json.dump(OUT, open(R + "kal_ctx.json", "w"), indent=0)
