"""Subgroup tests 2009-2025: which QBs / situations drop MORE (or less) in bad weather?
Effect within subgroup = (actual/expected in weather) / (actual/expected in normal games, same subgroup) - 1.
Diff CI = bootstrap over games of (effect A - effect B).  Persistence: does a QB's past bad-weather residual predict the next one?
  python -I research/wx_qb/splits.py  -> splits.json
"""
import json, pathlib
import numpy as np, pandas as pd
HERE = pathlib.Path(__file__).parent
rng = np.random.default_rng(5)


def gsum(x, m, a, e):
    z = x[m].groupby("game_id")[[a, e]].sum()
    return z[a].values, z[e].values


def boot(an, en, aw, ew, B):
    i = rng.integers(0, len(an), (B, len(an))); j = rng.integers(0, len(aw), (B, len(aw)))
    return (aw[j].sum(1) / ew[j].sum(1)) / (an[i].sum(1) / en[i].sum(1)) - 1


def sub_eff(x, sub, grp, a, e, B=400):
    out = {}
    bs = {}
    for k in sub:
        m = x.sg == k
        an, en = gsum(x, m & x.normal, a, e); aw, ew = gsum(x, m & x[grp], a, e)
        if len(aw) < 8:
            continue
        b = boot(an, en, aw, ew, B); bs[k] = b
        out[k] = {"eff": round(100 * ((aw.sum() / ew.sum()) / (an.sum() / en.sum()) - 1), 1), "lo": round(100 * np.percentile(b, 2.5), 1),
                  "hi": round(100 * np.percentile(b, 97.5), 1), "n": len(aw)}
    ks = list(bs)
    if len(ks) >= 2:
        d = bs[ks[-1]] - bs[ks[0]]
        out["diff_last_minus_first"] = [round(100 * np.mean(d), 1), round(100 * np.percentile(d, 2.5), 1), round(100 * np.percentile(d, 97.5), 1)]
    return out


def main():
    T = pd.read_parquet(HERE / "rows.parquet")
    T = T.sort_values(["season", "week"])
    T["P_epa_db"] = T.groupby("key").epa_db.transform(lambda s: s.shift().expanding().sum())
    H = T[(T.season <= 2025) & (T.n_prior >= 3) & (T.qbshare >= 0.8) & (T.e_att >= 20)].copy()
    H["wind15d"] = H.wind15_dry | H.wind20
    H["bad"] = H.rain | H.wind15any
    H["windy"] = (H.wind >= 10) & (H.precip_mm < 0.5) & ~H.snow
    # subgroup features (all pre-game)
    H["mob"] = (H.P_scr + H.P_qb_rush) / H.n_prior
    H["adot_p"] = H.er_adot
    H["epa_p"] = H.P_epa_db / H.P_db
    H["att_p"] = H.e_att
    P = pd.read_parquet("/home/claude/sa_raw/players.parquet", columns=["gsis_id", "rookie_season", "draft_year", "draft_round"])
    P["rk"] = P.rookie_season.fillna(P.draft_year)
    H = H.merge(P[["gsis_id", "rk"]].rename(columns={"gsis_id": "qb_id"}), on="qb_id", how="left")
    H["exp"] = H.season - H.rk
    # opponent pass D: yards per att allowed season-to-date vs league
    T2 = T[T.stype.isin(["REG", "POST"])].sort_values(["season", "week"]).copy()
    g = T2.groupby(["opp", "season"])
    T2["oy"] = g.pyds.transform(lambda s: s.shift().expanding().sum()); T2["oa"] = g.att.transform(lambda s: s.shift().expanding().sum())
    T2["opp_ypa"] = T2.oy / T2.oa
    H = H.merge(T2[["game_id", "team", "opp_ypa"]], on=["game_id", "team"], how="left")
    q = lambda s: pd.qcut(s.rank(method="first"), 3, labels=["lo", "mid", "hi"]).astype(str)
    SPL = {
        "mobility": q(H.mob), "adot": q(H.adot_p), "quality": q(H.epa_p), "volume": q(H.att_p), "opp_ypa": q(H.opp_ypa.fillna(H.opp_ypa.median())),
        "indoor_team": np.where(H.indoor_t, "indoor", "outdoor"), "warm_team": np.where(H.warm_t, "warm", "cold"),
        "exp": pd.cut(H.exp.fillna(5), [-1, 1, 4, 30], labels=["0-1", "2-4", "5+"]).astype(str),
        "spread": pd.cut(H.spr.fillna(0), [-40, -5.5, 5.5, 40], labels=["dog6", "close", "fav6"]).astype(str),
        "home": np.where(H.home == 1, "home", "away"), "turf": np.where(H.turf, "turf", "grass"),
        "imp": q(H.imp.fillna(H.imp.median())), "late": np.where(H.week >= 13, "wk13+", "wk1-12"),
        "night": np.where(pd.to_numeric(H.gametime.str[:2], errors="coerce").fillna(13) >= 19, "night", "day"),
    }
    res = {}
    for name, s in SPL.items():
        H["sg"] = pd.Series(np.asarray(s), index=H.index).astype(str)
        keys = [k for k in ["lo", "mid", "hi", "indoor", "outdoor", "warm", "cold", "0-1", "2-4", "5+", "dog6", "close", "fav6", "home", "away", "turf", "grass", "wk1-12", "wk13+", "day", "night"] if k in set(H.sg)]
        for grp in ["rain", "windy", "wind15d", "snow", "cold32"]:
            for st in ["pyds", "ptd", "cmp", "att", "int", "qb_rush_yds"]:
                r = sub_eff(H, keys, grp, st, "e_" + st, B=300)
                res[f"{name}|{grp}|{st}"] = r
        print(name, {k: v for k, v in res[f"{name}|rain|pyds"].items()}, flush=True)
    # dome team vs cold / warm team vs cold
    # persistence: residual = pyds/e_pyds ; for each QB, mean residual in previous bad games (rain or wind15) minus their normal-game mean residual
    H = H.sort_values(["season", "week"])
    H["res_y"] = H.pyds / H.e_pyds; H["res_t"] = (H.ptd - H.e_ptd)
    rows = []
    for qb, z in H.groupby("qb_id"):
        prior_bad_y, prior_bad_t = [], []
        for _, r in z.iterrows():
            if r.bad:
                if len(prior_bad_y) >= 2:
                    rows.append({"qb": qb, "past_y": np.mean(prior_bad_y), "past_t": np.mean(prior_bad_t), "now_y": r.res_y, "now_t": r.res_t, "k": len(prior_bad_y), "season": r.season})
                prior_bad_y.append(r.res_y); prior_bad_t.append(r.res_t)
    R = pd.DataFrame(rows)
    if len(R):
        cy = R[["past_y", "now_y"]].corr().iloc[0, 1]; ct = R[["past_t", "now_t"]].corr().iloc[0, 1]
        bs = [R.sample(len(R), replace=True, random_state=i)[["past_y", "now_y"]].corr().iloc[0, 1] for i in range(300)]
        R["tert"] = pd.qcut(R.past_y.rank(method="first"), 3, labels=["bad_hist", "mid", "good_hist"])
        res["persistence"] = {"n": len(R), "qbs": R.qb.nunique(), "corr_pyds": round(cy, 3), "ci": [round(np.percentile(bs, 2.5), 3), round(np.percentile(bs, 97.5), 3)],
                              "corr_ptd": round(ct, 3), "now_y_by_past_tertile": R.groupby("tert", observed=True).now_y.mean().round(3).to_dict()}
        print(res["persistence"])
    (HERE / "splits.json").write_text(json.dumps(res, indent=0))


if __name__ == "__main__":
    main()
