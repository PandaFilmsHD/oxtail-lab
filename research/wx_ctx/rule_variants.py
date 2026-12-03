"""Before/after for candidate tweaks to the weather-under rule (Kalshi 2025-26, L=48, rung +3, NO .40-.75).  python -I research/wx_ctx/rule_variants.py"""
exec(open('/home/claude/oxtail-lab/research/wx_ctx/kal_ctx.py').read().split('print("== replicate')[0])
ln = D[(D.side == "no") & (D.off == 0)].pivot_table(index="e", columns="L", values="line", aggfunc="first")
early = ln[[144, 120, 96]].bfill(axis=1).iloc[:, 0]
b = base(48).join((ln[48] - early).rename("mv"), on="e")
def wroi(z, w):
    return f"n={len(z)} units={w.sum():.0f} ROI={100*(z.pnl*w).sum()/(z.cost*w).sum():+.1f} 2025={100*(z.pnl*w)[z.season==2025].sum()/(z.cost*w)[z.season==2025].sum():+.1f} 2026={100*(z.pnl*w)[z.season==2026].sum()/(z.cost*w)[z.season==2026].sum():+.1f}"
one = pd.Series(1.0, index=b.index)
print("BEFORE base                        ", wroi(b, one))
print("skip if line fell 2+ (hypothesis)  ", wroi(b[~(b.mv <= -2)], one[~(b.mv <= -2)]))
w = one.copy(); w[b.mv <= -2] = 2; print("size 2u if fell 2+                 ", wroi(b, w))
w = np.where(b.f_rainq & b.f_windq, 1.5, np.where(b.f_rainq, 1.0, 0.75)); w = pd.Series(w, index=b.index)
print("tier 1.5 rain+wind/1 rain/0.75 wind", wroi(b, w))
print("require wind 12+ for wind-only     ", wroi(b[b.f_rainq | (b.f_wind >= 12)], one[b.f_rainq | (b.f_wind >= 12)]))
print("skip away_dome (no)                ", wroi(b[~b.away_dome], one[~b.away_dome]))
print("skip line<=41.5                    ", wroi(b[b.line > 41.5], one[b.line > 41.5]))
# rung fallback: if +3 not available/out of band, take +1.5 then +0 with same band
alt = D[(D.L == 48) & (D.side == "no") & D.qual & (D.c >= .4) & (D.c <= .75)]
pick = []
for e, g in alt.groupby("e"):
    for o in (3, 1.5, 4.5, 0):
        r = g[g.off == o]
        if len(r): pick.append(r.iloc[0]); break
P = pd.DataFrame(pick); print("rung fallback 3>1.5>4.5>0          ", wroi(P, pd.Series(1.0, index=P.index)))
# live add-on (separate bet, same games): under at the live 50c line at kick+2h, only qual@24h games
qd = D[(D.side == "no") & (D.off == 0)].pivot_table(index="e", columns="L", values="qual", aggfunc="first")
z = D[(D.L == -2) & (D.side == "no") & (D.off == 0) & D.e.map(qd.get(24) == True).fillna(False).astype(bool)]
print("live add-on kick+2h under (separate)", wroi(z, pd.Series(1.0, index=z.index)))
