"""Walk-forward test: does a player's usage / efficiency so far (and his team's pace) predict his rest-of-game yards
beyond live_kalshi.player_p (production: pregame baseline x time left, margin terms, 'usage today' = yards so far vs normal)?

usage: python research/live_pace/fit_players.py WORK_DIR   -> research/live_pace/results_players.json, coefs_players.json
Checkpoints: end Q1 (2700s left), half (1800), end Q3 (900). Regular season 2016-2025, test 2019-2025.
Note the pregame baseline here is the same 6-game-half-life average fit_live.py trains on (production uses props_lab projections).
"""
import sys, json
from pathlib import Path
import numpy as np
import pandas as pd
sys.path.insert(0, str(Path(__file__).resolve().parent))
import common as C

WORK = Path(sys.argv[1]); OUT = Path(__file__).resolve().parent
J = pd.read_parquet(WORK / "player_snaps.parquet")
TS = pd.read_parquet(WORK / "team_snaps.parquet", columns=["game_id", "T", "hs", "as"])
POS = {"rush_yds": ["RB", "QB", "WR"], "rec_yds": ["WR", "TE", "RB"], "pass_yds": ["QB"]}
BU = {"rush_yds": "b_car", "rec_yds": "b_tgt", "pass_yds": "b_att"}
FE = ["usage_vs_norm", "yds_per_use_vs_norm", "epa_per_use", "team_plays_pm", "team_ypp", "team_pass_rate", "team_implied"]
ALPH = [1e-4, 1e-3, 1e-2, 3e-2, 0.1]
TESTS = list(range(2019, 2026))
J = J.merge(TS, on=["game_id", "T"], how="inner")
J = J[J.season <= 2025]
res, coefs = {}, {}
for st, poss in POS.items():
    d = J[(J.stat == st) & J.position.isin(poss) & (J.n >= 3)].copy()
    d = d[(d["b_" + st] > 0.5) & d[BU[st]].notna()].reset_index(drop=True)
    d["f"] = d["T"] / 3600; el = 1 - d.f
    home = d.posteam == d.home
    d["m"] = np.where(home, d.hs - d["as"], d["as"] - d.hs)
    base = d["b_" + st].values
    mu = np.zeros(len(d))
    for pos in poss:
        k = (d.position == pos).values
        P = C.LM["players"][st][pos]; cc = P["c"]
        today = np.log((np.maximum(d.so_far.values[k], 0) + cc) / (base[k] * (1 - d.f.values[k]) + cc))
        d7 = np.clip(d.m.values[k], -24, 24) / 7
        X = np.column_stack([d7, d7 * (1 - d.f.values[k]), np.log(d.f.values[k]), today, today * (1 - d.f.values[k])])
        mu[k] = np.exp(P["icpt"] + X @ np.array(P["coef"])) * base[k] * d.f.values[k]
    d["prod"] = np.maximum(mu, 0.5)
    bu = d[BU[st]].clip(lower=0.3).values
    ypu = base / bu
    use = d.use.values
    d["usage_vs_norm"] = np.log((use + 1) / (bu * el + 1))
    d["yds_per_use_vs_norm"] = ((d.so_far.values + 4 * ypu) / (use + 4)) / np.maximum(ypu, 0.5) - 1
    d["epa_per_use"] = d.epa.values / (use + 3)
    d["team_plays_pm"] = d.t_plays / (el * 60) - 1.03
    d["team_ypp"] = (d.t_yds / d.t_plays.clip(lower=1) - 5.3) * np.minimum(1, d.t_plays / 20)
    d["team_pass_rate"] = (d.t_pass / d.t_plays.clip(lower=1) - 0.6) * np.minimum(1, d.t_plays / 20)
    d["team_implied"] = (np.where(home, (d.total_line + d.spread_line) / 2, (d.total_line - d.spread_line) / 2) - 22) / 7
    for pos in poss[1:]:
        d["is_" + pos] = (d.position == pos).astype(float)
    feats = FE + ["is_" + p for p in poss[1:]]
    Xf = d[feats].values.astype(float)
    Xr = d[["is_" + p for p in poss[1:]]].values.astype(float) if len(poss) > 1 else np.zeros((len(d), 0))
    y = d.rem.clip(lower=0).values; pr = d["prod"].values
    scale = 30 if st == "pass_yds" else 15
    preds = {"recal": np.full(len(d), np.nan), "flow": np.full(len(d), np.nan)}
    pov = {k: {kk: np.full(len(d), np.nan) for kk in (-1, 0, 1)} for k in ("prod", "recal", "flow")}
    lines = {kk: np.floor(d.so_far.values + pr) + 0.5 + kk * scale for kk in (-1, 0, 1)}

    def fit(Xv, tr, a):
        if Xv.shape[1] == 0:
            return {"mean": [], "sd": [], "coef": [], "icpt": float(np.log(y[tr].sum() / pr[tr].sum()))}
        return C.fit_pois(Xv[tr], y[tr], pr[tr], a)

    def pick(Xv, se, T):
        if Xv.shape[1] == 0:
            return None
        tr = (d.season.values < se - 1) & (d["T"].values == T); va = (d.season.values == se - 1) & (d["T"].values == T)
        return min(ALPH, key=lambda a: C.dev(y[va], C.pred_pois(fit(Xv, tr, a), Xv[va]) * pr[va]))

    for se in TESTS:
        for T in (2700, 1800, 900):
            tr = (d.season.values < se) & (d["T"].values == T); idx = np.where((d.season.values == se) & (d["T"].values == T))[0]
            rp = y[tr] / pr[tr]
            for kk in (-1, 0, 1):
                pov["prod"][kk][idx] = C.p_over(d.so_far.values[idx], pr[idx], rp, lines[kk][idx])
            for k, Xv in (("recal", Xr), ("flow", Xf)):
                c = fit(Xv, tr, pick(Xv, se, T))
                preds[k][idx] = C.pred_pois(c, Xv[idx]) * pr[idx]
                rr = y[tr] / (C.pred_pois(c, Xv[tr]) * pr[tr])
                for kk in (-1, 0, 1):
                    pov[k][kk][idx] = C.p_over(d.so_far.values[idx], preds[k][idx], rr, lines[kk][idx])
    out = {}
    for T in (2700, 1800, 900, "all"):
        mk = d.season.isin(TESTS).values & ((d["T"].values == T) if T != "all" else True)
        o = {"n": int(mk.sum()), "mae": {"prod": round(float(np.mean(np.abs(y[mk] - pr[mk]))), 2)}, "dev": {"prod": round(C.dev(y[mk], pr[mk]), 3)},
             "bias": {"prod": round(float(np.mean(y[mk] - pr[mk])), 2)}}
        for k in preds:
            o["mae"][k] = round(float(np.mean(np.abs(y[mk] - preds[k][mk]))), 2); o["dev"][k] = round(C.dev(y[mk], preds[k][mk]), 3)
            o["bias"][k] = round(float(np.mean(y[mk] - preds[k][mk])), 2)
        o["ou_logloss"] = {k: round(float(np.mean([C.logloss(pov[k][kk][mk], (d.so_far.values[mk] + y[mk] > lines[kk][mk]).astype(float)) for kk in (-1, 0, 1)])), 4) for k in pov}
        out[str(T)] = o
    # final fits for effects / shipping
    eff, cf = {}, {}
    for upto in (2024, 2025):
        for T in (2700, 1800, 900):
            tr = (d.season.values <= upto) & (d["T"].values == T)
            a = pick(Xf, upto + 1, T); c = fit(Xf, tr, a); c["alpha"] = a; c["feats"] = feats
            k = C.pred_pois(c, Xf[tr]); c["clip"] = [round(float(np.percentile(k, 0.5)), 3), round(float(np.percentile(k, 99.5)), 3)]
            cf.setdefault(f"thru{upto}", {})[str(T)] = c
            if upto == 2025:
                eff[str(T)] = {"avg_rest_yds": round(float(pr[tr].mean()), 1), "pct_per_1sd": {f: round((np.exp(b) - 1) * 100, 1) for f, b in zip(feats, c["coef"])}}
    out["effects"] = eff
    res[st], coefs[st] = out, cf
    print(st, json.dumps(out["all"]), flush=True)
(OUT / "results_players.json").write_text(json.dumps(res, indent=1))
(OUT / "coefs_players.json").write_text(json.dumps(coefs))
