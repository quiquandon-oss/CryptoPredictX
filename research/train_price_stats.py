"""Learns the frozen settings of `models/price_stats.py` (owner decision 99). Run by hand, never by a workflow.

    python research/train_price_stats.py <prices.npz> [--write]        needs numpy and scikit-learn

prices.npz: `t` = END of each 15-minute bar (epoch seconds, UTC), `c` = close, Bitstamp BTC/USD, 1 Jan 2017 to 31 Dec 2023.
The script stops if a later bar is in the file: the sealed test period (from 1 Jan 2024) is not used here.
Labels, k, sigma and B1 follow `crates/cpx-ledger/src/baseline.rs`. All settings below were fixed before this script was run.
Without --write it only prints the walk-forward result: for each year 2019 to 2023, learned on earlier years only.
"""
import hashlib
import json
import sys
from pathlib import Path

import numpy as np
import sklearn
from sklearn.ensemble import HistGradientBoostingClassifier
from sklearn.linear_model import LogisticRegression
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from models.price_stats import HOURS, MOVE_HOURS, VOL_HOURS  # noqa: E402

SEALED = 1_704_067_200        # 1 Jan 2024 00:00 UTC
N_VOL = 13


def rolling_mean(x, n):
    total = np.r_[0.0, np.cumsum(x)]
    out = np.full(len(x), np.nan)
    out[n - 1:] = (total[n:] - total[:-n]) / n
    return out


def table(t, c, h):
    """One row per full hour: inputs, label and the B1 chances. Every number uses bars up to that hour only."""
    p, n = np.log(c), 4 * h
    r = np.r_[0.0, np.diff(p)]
    sq = r * r
    vol = {k: np.sqrt(np.maximum(rolling_mean(sq, 4 * k), 0)) + 1e-6 for k in (24, *VOL_HOURS)}
    m = rolling_mean(r, 96)
    sigma = np.sqrt(np.maximum(rolling_mean(sq, 96) - m * m, 0) * 96 / 95)
    hour = np.where(t % 3600 == 0)[0]
    hour = hour[hour >= 4 * 24 * 32]
    ret = np.full(len(t), np.nan)
    ret[:-n] = p[n:] - p[:-n]
    x = ret / (sigma * np.sqrt(n))
    keep, k, label, b1 = [], [], [], []
    for i in hour:
        w = x[i - 2880:i - n + 1:4]        # hourly origins of the last 30 days whose result is known
        w = w[np.isfinite(w)]
        if i + n >= len(t) or not sigma[i] > 0 or len(w) < 200:
            continue
        q = np.quantile(np.abs(w), 1 / 3)
        share = np.array([(w > q).sum(), (w < -q).sum(), (np.abs(w) <= q).sum()]) + 1.0
        keep.append(i), k.append(q), b1.append(share / share.sum()), label.append(0 if x[i] > q else 1 if x[i] < -q else 2)
    i, k = np.array(keep), np.array(k)
    hr, wd = t[i] // 3600 % 24, (t[i] // 86400 + 3) % 7
    cols = [np.log(vol[v][i] / vol[24][i]) for v in VOL_HOURS] + [np.log(k)]
    for turns in (1, 2):
        cols += [np.sin(2 * np.pi * turns * hr / 24), np.cos(2 * np.pi * turns * hr / 24)]
    cols += [wd >= 5, wd == 4, wd == 6]
    cols += [np.clip((p[i] - p[i - 4 * v]) / (sigma[i] * np.sqrt(4 * v)), -6, 6) for v in MOVE_HOURS]
    return t[i], np.column_stack(cols).astype(float), np.array(label), np.array(b1), k, sigma[i]


def learn(h, x, y):
    if h == 24:
        return make_pipeline(StandardScaler(), LogisticRegression(C=0.1, max_iter=500)).fit(x[:, :N_VOL], y)
    return HistGradientBoostingClassifier(max_iter=120, learning_rate=0.03, max_leaf_nodes=8, min_samples_leaf=400,
                                          l2_regularization=50, early_stopping=False, random_state=0).fit(x, y)


def chances(h, model, x):
    p = model.predict_proba(x[:, :N_VOL] if h == 24 else x)
    return 0.97 * p + 0.01


def export(h, model):
    if h == 24:
        s, m = model[0], model[1]
        return {"kind": "logistic", "mean": s.mean_.tolist(), "scale": s.scale_.tolist(),
                "intercept": m.intercept_.tolist(), "weights": m.coef_.tolist()}
    trees = [[], [], []]
    for step in model._predictors:
        for c, tree in enumerate(step):
            trees[c].append([[float(n["value"])] if n["is_leaf"] else
                             [int(n["feature_idx"]), float(n["num_threshold"]), int(n["left"]), int(n["right"])] for n in tree.nodes])
    return {"kind": "trees", "base": model._baseline_prediction.ravel().tolist(), "trees": trees}


def main():
    z = np.load(sys.argv[1])
    t, c = z["t"].astype(np.int64), z["c"]
    if t[-1] > SEALED or np.isnan(c).any() or (np.diff(t) != 900).any():
        sys.exit("stop: the file has a gap or a price of the sealed test period")
    out = {"version": "price-stats-v1", "learned_on": "Bitstamp BTC/USD, 15-minute closes, 2017-01-01 to 2023-12-31",
           "closes_sha256": hashlib.sha256(c.astype("<f8").tobytes()).hexdigest(), "scikit_learn": sklearn.__version__, "horizons": {}}
    rng = np.random.default_rng(20261224)
    for name, h in HOURS.items():
        when, x, y, b1, _, _ = table(t, c, h)
        year, loss = when.astype("datetime64[s]").astype("datetime64[Y]").astype(int) + 1970, []
        p = np.full((len(y), 3), np.nan)
        for q in range(2019, 2024):
            start = when[year == q][0]
            old = when + 3600 * h <= start
            p[year == q] = chances(h, learn(h, x[old], y[old]), x[year == q])
        s = year >= 2019
        i = np.arange(s.sum())
        gain = -np.log(b1[s][i, y[s]]) + np.log(p[s][i, y[s]])
        base = -np.log(b1[s][i, y[s]]).mean()
        block = (when[s] - when[s][0]) // (14 * 86400)
        a, b = np.bincount(block, gain), np.bincount(block)
        d = rng.integers(0, len(a), (4000, len(a)))
        lo, hi = np.quantile(a[d].sum(1) / b[d].sum(1), [0.025, 0.975])
        w = y[s] < 2
        print(f"{name}: B1 {base:.4f}, gain {100 * gain.mean() / base:+.2f}% [{100 * lo / base:+.2f}, {100 * hi / base:+.2f}], "
              f"by year {[round(float(100 * gain[year[s] == q].mean() / base), 1) for q in range(2019, 2024)]}, "
              f"direction {100 * ((p[s][w, 0] > p[s][w, 1]) == (y[s][w] == 0)).mean():.1f}% (B1 {100 * ((b1[s][w, 0] > b1[s][w, 1]) == (y[s][w] == 0)).mean():.1f}%)")
        out["horizons"][name] = export(h, learn(h, x, y))
    if "--write" in sys.argv:
        (ROOT / "models" / "price_stats.json").write_text(json.dumps(out, separators=(",", ":")) + "\n")


if __name__ == "__main__":
    main()
