"""Shared helpers: production baseline (scripts/live_kalshi.team_rem means), snapshot -> feature dicts, fitting."""
import json, math
from pathlib import Path
import numpy as np
import pandas as pd
from sklearn.linear_model import PoissonRegressor, Ridge

ROOT = Path(__file__).resolve().parents[2]
LM = json.loads((ROOT / "data" / "live_model.json").read_text())


def prod_team_mu(hs, as_, secs, total, spread):
    """mean rest-of-game points per team exactly as live_kalshi.team_rem builds them (incl. pair-ratio means).
    Note: data/live_model.json was fit on 2016-2025, so on 2016-2025 this baseline is partly in-sample (favours the baseline)."""
    T = LM["team"]; c = np.array(T["coef"])
    hs, as_, secs, total, spread = map(lambda v: np.asarray(v, float), (hs, as_, secs, total, spread))
    f = secs / 3600
    imp_h, imp_a = (total + spread) / 2, (total - spread) / 2
    out = []
    for m, imp in ((hs - as_, imp_h), (as_ - hs, imp_a)):
        d7 = np.clip(m, -24, 24) / 7
        X = np.column_stack([d7, d7 * (1 - f), np.log(np.maximum(f, 1e-3)), np.abs(np.clip(m, -24, 24)) / 7 * (1 - f)])
        out.append(np.exp(T["icpt"] + X @ c) * np.maximum(0.5, imp * f))
    checks = np.array(LM["check"])
    near = checks[np.abs(secs[:, None] - checks[None, :]).argmin(1)]
    pm = {int(k): np.array(v).mean(0) for k, v in T["pairs"].items()}
    rh = np.array([pm[int(n)][0] for n in near]); ra = np.array([pm[int(n)][1] for n in near])
    return out[0] * rh, out[1] * ra


def snap_dict(S):
    d = {c: S[c].values for c in S.columns}
    d["as_"] = S["as"].values
    d["secs_left"] = S["T"].values if "T" in S else S["secs_left"].values
    d["h_nonoff_td"] = S["h_nonoff_td"].values; d["a_nonoff_td"] = S["a_nonoff_td"].values
    return d


def dev(y, mu):
    mu = np.maximum(mu, 1e-6)
    return float(np.mean(2 * (np.where(y > 0, y * np.log(np.maximum(y, 1e-9) / mu), 0) - (y - mu))))


def fit_pois(X, y, base, alpha):
    """Poisson GLM for y/base (= multiplier on the baseline), standardized X, L2 penalty alpha."""
    mu_, sd_ = X.mean(0), X.std(0) + 1e-9
    m = PoissonRegressor(alpha=alpha, max_iter=3000).fit((X - mu_) / sd_, y / base, sample_weight=base)
    return {"mean": mu_.tolist(), "sd": sd_.tolist(), "coef": m.coef_.tolist(), "icpt": float(m.intercept_)}


def pred_pois(c, X):
    return np.exp(c["icpt"] + ((X - np.array(c["mean"])) / np.array(c["sd"])) @ np.array(c["coef"]))


def fit_ridge(X, y, alpha):
    mu_, sd_ = X.mean(0), X.std(0) + 1e-9
    m = Ridge(alpha=alpha).fit((X - mu_) / sd_, y)
    return {"mean": mu_.tolist(), "sd": sd_.tolist(), "coef": m.coef_.tolist(), "icpt": float(m.intercept_)}


def pred_ridge(c, X):
    return c["icpt"] + ((X - np.array(c["mean"])) / np.array(c["sd"])) @ np.array(c["coef"])


def p_over(now, mu, ratios, line):
    """P(now + mu * r > line) with r drawn from training ratios (rest-of-game actual / predicted)."""
    r = np.asarray(ratios)
    return np.array([np.mean(n + m * r > L) for n, m, L in zip(now, mu, line)])


def logloss(p, y):
    p = np.clip(p, 0.01, 0.99)
    return float(-np.mean(y * np.log(p) + (1 - y) * np.log(1 - p)))


def boot_ci(groups, pnl, stake, n=4000, seed=0):
    """game-clustered bootstrap of ROI = sum(pnl)/sum(stake)."""
    g = pd.Series(groups).astype("category").cat.codes.values
    G = g.max() + 1
    P = np.bincount(g, weights=pnl, minlength=G); S = np.bincount(g, weights=stake, minlength=G)
    rng = np.random.default_rng(seed)
    out = []
    for _ in range(n):
        i = rng.integers(0, G, G)
        out.append(P[i].sum() / max(S[i].sum(), 1e-9))
    return [round(float(np.percentile(out, 2.5)) * 100, 1), round(float(np.percentile(out, 97.5)) * 100, 1)]
