"""A second calculation of M1 after the final test (docs/g5-result.md, "Checks after the test"). Run by hand; changes nothing.

    python research/g5_second_check.py <g5 data folder>          needs numpy and scipy, and the opened sealed files

Own code: reading of the prices, volatility, inputs, regression solver (L-BFGS instead of Newton), smoothing and score.
Taken from the first program: k, the labels and the reference B3. It was written after the result was known, so it can
only find a calculation fault. It is no second proof. The weekend table is a description, chosen after the test.
"""
from __future__ import annotations

import csv
import datetime as dt
import json
import math
import sys
from pathlib import Path

import numpy as np
from scipy.optimize import minimize

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from models import g5_history as g  # noqa: E402
from research import g5_test  # noqa: E402

UTC, DAY = dt.timezone.utc, dt.timedelta(days=1)


def fit(x: np.ndarray, y: np.ndarray, l2: float) -> np.ndarray:
    n, d = x.shape
    z, t = np.column_stack([np.ones(n), x]), np.eye(3)[y]

    def loss(w):
        w = w.reshape(d + 1, 3)
        s = z @ w
        s -= s.max(1, keepdims=True)
        q = np.exp(s)
        q /= q.sum(1, keepdims=True)
        return -(t * np.log(q + 1e-300)).sum() + l2 / 2 * (w[1:] ** 2).sum(), (z.T @ (q - t) + l2 * np.vstack([np.zeros(3), w[1:]])).ravel()

    return minimize(loss, np.zeros((d + 1) * 3), jac=True, method="L-BFGS-B", options={"maxiter": 3000, "ftol": 1e-14, "gtol": 1e-8}).x.reshape(d + 1, 3)


def main(argv: list[str]) -> int:
    folder, close = Path(argv[1]), {}
    for name in ("bitstamp.csv", "sealed/bitstamp.csv"):
        with open(folder / name, newline="") as f:
            for t, c, v in csv.reader(f):
                if float(v) > 0:
                    close[int(t) // 900_000 + 1] = float(c)                      # the end of the bar
    first, last = (int(dt.datetime(*d, tzinfo=UTC).timestamp()) // 900 for d in ((2018, 1, 1), (2026, 12, 19)))
    log = np.array([math.log(close[i]) if i in close else np.nan for i in range(first + 1, last + 1)])
    step = np.diff(log, prepend=np.nan)

    h, *_ = g5_test.read(folder, True)
    at, y = h.origins, h.label
    days = [dt.datetime.fromtimestamp(e / 1000, UTC) for e in h.ends[at]]

    def vol(i, n, need):
        x = step[max(0, i - n + 1):i + 1]
        x = x[~np.isnan(x)]
        return x.std(ddof=1) if i - n + 1 >= 0 and len(x) >= need * n else np.nan

    v = {n: np.array([vol(i, n * 96, 1 if n == 1 else .99) for i in at]) for n in (1, 7, 30)}
    r = {n: np.array([log[i] - log[i - n * 96] if i >= n * 96 else np.nan for i in at]) for n in (1, 7, 30)}
    weekend = lambda t0: np.mean([(t0 + dt.timedelta(hours=q + .5)).weekday() >= 5 for q in range(24)])
    x = np.column_stack([np.log(v[1] / v[30]), np.log(v[7] / v[30]), np.log(h.k), *[r[n] / (v[30] * math.sqrt(96 * n)) for n in (1, 7, 30)],
                         np.abs(r[1] / (v[30] * math.sqrt(96))), [weekend(t) for t in days], [weekend(t - DAY) for t in days],
                         *[[float(t.hour == q) for t in days] for q in (6, 12, 18)]])
    ok, p = ~np.isnan(x).any(1), np.full((len(at), 3), np.nan)
    for year in (2024, 2025, 2026):
        start = dt.datetime(year, 1, 1, tzinfo=UTC)
        train, use = ok & (y >= 0) & np.array([t + DAY < start for t in days]), ok & np.array([t.year == year for t in days])
        m, s = x[train].mean(0), x[train].std(0)
        q = np.column_stack([np.ones(use.sum()), (x[use] - m) / s]) @ fit((x[train] - m) / s, y[train], 100.)
        q = np.exp(q - q.max(1, keepdims=True))
        p[use] = .01 + .97 * q / q.sum(1, keepdims=True)

    b3, sealed = g.baseline(h, "B3"), np.array([t.year >= 2024 for t in days])
    use = sealed & (y >= 0) & ~np.isnan(p).any(1) & ~np.isnan(b3).any(1)
    mine, ref = np.full(len(at), np.nan), np.full(len(at), np.nan)
    mine[use], ref[use] = -np.log(p[use, y[use]]), -np.log(b3[use, y[use]])
    gain = ref - mine
    saved = np.array([np.nan if q is None else q for q in json.loads((ROOT / "docs" / "g5-final-gains.json").read_text())["M1"]])
    own = gain[sealed]
    if not np.isnan(own[len(saved):]).all():                                        # the last places have no outcome yet
        raise SystemExit("more forecasts than in the final test")
    own = own[:len(saved)]
    same = np.array_equal(np.isnan(saved), np.isnan(own))
    print(f"forecasts {use.sum()}, gain {100 * gain[use].mean() / ref[use].mean():+.2f}%, loss M1 {mine[use].mean():.6f}, loss B3 {ref[use].mean():.6f}")
    print(f"same places as g5-final-gains.json: {same}, largest difference of one gain {np.nanmax(np.abs(saved - own)):.1e}")
    calm = y == g.NEUTRAL
    for name, part in (("all 24 hours on a weekend", x[:, 7] > .99), ("partly weekend", (x[:, 7] > .01) & (x[:, 7] < .99)), ("no weekend", x[:, 7] < .01)):
        q = use & part
        print(f"{name:26s} {q.sum():5d}  gain {100 * gain[q].mean() / ref[q].mean():+.1f}%  real NEUTRAL {100 * calm[q].mean():.0f}%  M1 {100 * p[q, g.NEUTRAL].mean():.0f}%  B3 {100 * b3[q, g.NEUTRAL].mean():.0f}%")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
