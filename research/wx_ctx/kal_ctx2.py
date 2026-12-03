"""Follow-ups: persistence filters at L=48, line-drop buckets, overlap, in-game by period, practical rule variants.  python -I research/wx_ctx/kal_ctx2.py"""
import sys; sys.argv=['x']
exec(open('/home/claude/oxtail-lab/research/wx_ctx/kal_ctx.py').read().split('print("== replicate')[0])
ln = D[(D.side == "no") & (D.off == 0)].pivot_table(index="e", columns="L", values="line", aggfunc="first")
qd = D[(D.side == "no") & (D.off == 0)].pivot_table(index="e", columns="L", values="qual", aggfunc="first")
early = ln[[144, 120, 96]].bfill(axis=1).iloc[:, 0]
b = base(48).join((ln[48] - early).rename("mv"), on="e")
print("== line move buckets before L=48 bet ==")
for lo, hi in [(-99, -3), (-2.5, -2), (-1.5, -1), (-0.5, -0.5), (0, 0), (0.5, 99)]:
    st(b[(b.mv >= lo) & (b.mv <= hi)], f"mv in [{lo},{hi}]")
st(b[b.mv <= -1], "fell 1+"); st(b[b.mv > -1], "fell <1 or up")
print("== persistence at L=48: also qualified at 96h or 72h? ==")
p_early = (qd.get(96) == True) | (qd.get(72) == True)
b["pers"] = b.e.map(p_early)
st(b[b.pers == True], "L48 qual & qual at 72/96"); st(b[b.pers != True], "L48 qual, NOT qual at 72/96 (new)")
b["still24"] = b.e.map(qd.get(24) == True)
st(b[b.still24 == True], "L48 bet, still qual at 24 (hindsight)"); st(b[b.still24 != True], "L48 bet, cleared by 24 (hindsight)")
st(b[(b.mv <= -2) & (b.pers == True)], "fell2+ & persistent"); st(b[(b.mv > -2) & (b.pers == True)], "fell<2 & persistent"); st(b[(b.mv <= -2) & (b.pers != True)], "fell2+ & new")
print("== practical rule variants (one bet per game) ==")
b24 = base(24); b24["pers"] = b24.e.map(p_early)
st(b, "V0 base: L48 +3")
st(b[b.pers == True], "V1 L48 +3 only if also qual at 72/96")
v2 = pd.concat([b[b.pers == True], b24[(b24.pers != True) & ~b24.e.isin(b.e)]]); st(v2, "V2 L48 if persistent else wait & bet L24 if still qual")
st(b[b.line >= 42], "V3 L48 +3, line>=42"); 
b1 = D[(D.L == 48) & (D.off == 1.5) & (D.side == "no") & (D.c >= .4) & (D.c <= .75) & D.qual]
st(b1, "rung +1.5 L48 (band .40-.75)")
print("== in-game by elapsed time, forecast-qual (pre-game L=24 qual) vs other outdoor ==")
q24 = qd.get(24) == True
for L in (-1, -2):
    z = D[(D.L == L) & (D.side == "no") & (D.off == 0)]
    st(z[z.e.map(q24) == True], f"live L={L} qual@24h"); st(z[z.e.map(q24) != True], f"live L={L} not qual")
    for off in (3,):
        z = D[(D.L == L) & (D.side == "no") & (D.off == off)]; st(z[z.e.map(q24) == True], f"live L={L} off+{off} qual@24h")
