"""Walk-forward test of pace/flow features for live game totals and margins.

usage: python research/live_pace/fit_eval.py WORK_DIR
Reads WORK_DIR/team_snaps.parquet (from build.py). Writes research/live_pace/results_totals.json, coefs.json.
Test seasons 2019-2025, each fit only on earlier seasons (2016..s-1). Ridge strength picked on season s-1 (fit on < s-1).
"""
import sys, json
from pathlib import Path
import numpy as np
import pandas as pd
sys.path.insert(0, str(Path(__file__).resolve().parent))
import common as C
import model as M

WORK = Path(sys.argv[1]); OUT = Path(__file__).resolve().parent
S = pd.read_parquet(WORK / "team_snaps.parquet")
S = S[S.total_line.notna() & S.spread_line.notna() & S.home_score.notna()].reset_index(drop=True)
S["now"] = S.hs + S["as"]
S["y"] = (S.hrem + S.arem).clip(lower=0)
S["ym"] = S.hrem - S.arem
bh, ba = C.prod_team_mu(S.hs, S["as"], S["T"], S.total_line, S.spread_line)
S["base"] = np.maximum(bh + ba, 0.5); S["base_m"] = bh - ba
D = C.snap_dict(S)
X = {"recal": np.zeros((len(S), 0)), "live": M.total_features(D, "live"), "full": M.total_features(D, "full")}
XM = {"recal": M.margin_features(D, True)[:, :2], "live": M.margin_features(D, True), "full": M.margin_features(D, False)}
ALPH = [1e-4, 1e-3, 3e-3, 1e-2, 3e-2, 0.1]
RALPH = [1, 10, 100, 1000, 5000]
TESTS = list(range(2019, 2026))
CHK = sorted(S["T"].unique(), reverse=True)
KS = [-7, -3, 0, 3, 7]
print("snapshots", len(S), "games", S.game_id.nunique())


def fit_t(Xv, tr, alpha):
    if Xv.shape[1] == 0:
        k = S.y.values[tr].sum() / S.base.values[tr].sum()
        return {"mean": [], "sd": [], "coef": [], "icpt": float(np.log(k))}
    return C.fit_pois(Xv[tr], S.y.values[tr], S.base.values[tr], alpha)


def pick_alpha(Xv, se, T):
    if Xv.shape[1] == 0:
        return None
    tr = (S.season.values < se - 1) & (S["T"].values == T); va = (S.season.values == se - 1) & (S["T"].values == T)
    best = min(ALPH, key=lambda a: C.dev(S.y.values[va], C.pred_pois(fit_t(Xv, tr, a), Xv[va]) * S.base.values[va]))
    return best


def pick_ralpha(Xv, se, T):
    tr = (S.season.values < se - 1) & (S["T"].values == T); va = (S.season.values == se - 1) & (S["T"].values == T)
    r = (S.ym - S.base_m).values
    return min(RALPH, key=lambda a: np.mean(np.abs(r[va] - C.pred_ridge(C.fit_ridge(Xv[tr], r[tr], a), Xv[va]))))


pred = {k: np.full(len(S), np.nan) for k in X}
pov = {k: {kk: np.full(len(S), np.nan) for kk in KS} for k in list(X) + ["prod"]}
predm = {k: np.full(len(S), np.nan) for k in XM}
pwin = {k: np.full(len(S), np.nan) for k in list(XM) + ["prod"]}
lines = {kk: np.floor(S.now + S.base).values + 0.5 + kk for kk in KS}
pairs = {int(k): np.array(v) for k, v in C.LM["team"]["pairs"].items()}
for se in TESTS:
    for T in CHK:
        tr = (S.season.values < se) & (S["T"].values == T); te = (S.season.values == se) & (S["T"].values == T)
        idx = np.where(te)[0]
        # production: ratio distribution from training seasons, around the production mean
        r_prod = S.y.values[tr] / S.base.values[tr]
        for kk in KS:
            pov["prod"][kk][idx] = C.p_over(S.now.values[idx], S.base.values[idx], r_prod, lines[kk][idx])
        for k, Xv in X.items():
            c = fit_t(Xv, tr, pick_alpha(Xv, se, T))
            mu_tr = C.pred_pois(c, Xv[tr]) * S.base.values[tr]
            pred[k][idx] = C.pred_pois(c, Xv[idx]) * S.base.values[idx]
            rr = S.y.values[tr] / mu_tr
            for kk in KS:
                pov[k][kk][idx] = C.p_over(S.now.values[idx], pred[k][idx], rr, lines[kk][idx])
        # margins
        r = (S.ym - S.base_m).values
        m_now = (S.hs - S["as"]).values
        for k, Xv in XM.items():
            c = C.fit_ridge(Xv[tr], r[tr], pick_ralpha(Xv, se, T))
            res_tr = r[tr] - C.pred_ridge(c, Xv[tr])
            predm[k][idx] = S.base_m.values[idx] + C.pred_ridge(c, Xv[idx])
            fin = m_now[idx, None] + predm[k][idx, None] + res_tr[None, :]
            pwin[k][idx] = (fin > 0.5).mean(1) + 0.5 * (np.abs(fin) <= 0.5).mean(1)
        res_p = r[tr]
        fin = m_now[idx, None] + S.base_m.values[idx, None] + res_p[None, :]
        pwin["prod"][idx] = (fin > 0.5).mean(1) + 0.5 * (np.abs(fin) <= 0.5).mean(1)
    print("season", se, "done", flush=True)

te = S.season.isin(TESTS).values
res = {"n_snapshots_test": int(te.sum()), "n_games_test": int(S[te].game_id.nunique()), "test_seasons": TESTS, "by_T": {}, "overall": {}}


def block(mask):
    y = S.y.values[mask]; out = {"n": int(mask.sum())}
    out["mae"] = {"prod": round(float(np.mean(np.abs(y - S.base.values[mask]))), 3)}
    out["bias"] = {"prod": round(float(np.mean(y - S.base.values[mask])), 3)}
    out["dev"] = {"prod": round(C.dev(y, S.base.values[mask]), 4)}
    for k in X:
        out["mae"][k] = round(float(np.mean(np.abs(y - pred[k][mask]))), 3)
        out["bias"][k] = round(float(np.mean(y - pred[k][mask])), 3)
        out["dev"][k] = round(C.dev(y, pred[k][mask]), 4)
    out["ou_logloss"] = {}
    for k in pov:
        ll = []
        for kk in KS:
            yo = (S.y.values[mask] + S.now.values[mask] > lines[kk][mask]).astype(float)
            ll.append(C.logloss(pov[k][kk][mask], yo))
        out["ou_logloss"][k] = round(float(np.mean(ll)), 4)
    ym = S.ym.values[mask]
    out["margin_mae"] = {"prod": round(float(np.mean(np.abs(ym - S.base_m.values[mask]))), 3)}
    for k in XM:
        out["margin_mae"][k] = round(float(np.mean(np.abs(ym - predm[k][mask]))), 3)
    fm = (S.home_score - S.away_score).values[mask]; nt = fm != 0
    out["win_logloss"] = {k: round(C.logloss(pwin[k][mask][nt], (fm[nt] > 0).astype(float)), 4) for k in pwin}
    return out


res["overall"] = block(te)
for T in CHK:
    res["by_T"][str(T)] = block(te & (S["T"].values == T))
# the CIN@CLE situation: early games running 2+ TDs over pregame pace
hot = te & (S["T"].values >= 2700) & (((S.now - S.total_line * (1 - S["T"] / 3600)) >= 14).values)
cold = te & (S["T"].values >= 2700) & (((S.now - S.total_line * (1 - S["T"] / 3600)) <= -10).values)
res["hot_start_14plus_over_pace_by_Q1end_or_earlier"] = block(hot)
res["cold_start_10plus_under_pace_by_Q1end_or_earlier"] = block(cold)
hot2 = te & (S["T"].values == 1800) & (((S.now - S.total_line * 0.5) >= 14).values)
res["hot_half_14plus_over_pace_at_half"] = block(hot2)

# final coefficients: fit through 2024 (for the 2025 Kalshi test), through 2025 (for 2026 + shipping)
coefs = {"total": {}, "margin": {}, "note": "per checkpoint (seconds left). total: Poisson multiplier on team_rem's rest-of-game points. margin: points added to home-minus-away rest-of-game margin."}
effects = {}
for upto in (2024, 2025):
    ct, cm = {}, {}
    for v in ("live", "full"):
        ct[v], cm[v] = {}, {}
        for T in CHK:
            tr = (S.season.values <= upto) & (S["T"].values == T)
            a = pick_alpha(X[v], upto + 1, T)
            c = fit_t(X[v], tr, a); c["alpha"] = a
            k = C.pred_pois(c, X[v][tr]); c["clip"] = [round(float(np.percentile(k, 0.5)), 3), round(float(np.percentile(k, 99.5)), 3)]
            c["feats"] = M.FEATS[v]
            ct[v][str(int(T))] = c
            r = (S.ym - S.base_m).values
            ra = pick_ralpha(XM[v], upto + 1, T)
            c2 = C.fit_ridge(XM[v][tr], r[tr], ra); c2["alpha"] = ra
            s2 = C.pred_ridge(c2, XM[v][tr]); c2["clip"] = [round(float(np.percentile(s2, 0.5)), 2), round(float(np.percentile(s2, 99.5)), 2)]
            c2["feats"] = M.MARGIN_LIVE if v == "live" else M.MARGIN_FEATS
            cm[v][str(int(T))] = c2
            if upto == 2025:
                bm = float(S.base.values[tr].mean())
                effects.setdefault(v, {})[str(int(T))] = {
                    "avg_rest_pts": round(bm, 1),
                    "pct_per_1sd": {f: round((np.exp(b) - 1) * 100, 1) for f, b in zip(M.FEATS[v], c["coef"])},
                    "pts_per_1sd": {f: round((np.exp(b) - 1) * bm, 2) for f, b in zip(M.FEATS[v], c["coef"])},
                    "sd": {f: round(s, 3) for f, s in zip(M.FEATS[v], c["sd"])},
                    "margin_pts_per_1sd": {f: round(b, 2) for f, b in zip(c2["feats"], c2["coef"])},
                }
    coefs[f"total_thru{upto}"], coefs[f"margin_thru{upto}"] = ct, cm
coefs["total"], coefs["margin"] = coefs["total_thru2025"], coefs["margin_thru2025"]
res["effects"] = effects
# simple fact check: does early scoring pace predict the rest beyond production?
fact = {}
for T in CHK:
    m = (S["T"].values == T)
    resid = S.y.values[m] - S.base.values[m]
    pv = (S.now.values[m] - S.total_line.values[m] * (1 - T / 3600))
    b = np.polyfit(pv, resid, 1)[0]
    fact[str(int(T))] = {"rest_pts_per_extra_pt_so_far": round(float(b), 3), "corr": round(float(np.corrcoef(pv, resid)[0, 1]), 3)}
res["raw_pace_slope_all_seasons"] = fact
(OUT / "results_totals.json").write_text(json.dumps(res, indent=1))
(OUT / "coefs.json").write_text(json.dumps(coefs))
print(json.dumps(res["overall"], indent=1))
