"""G5 history test for Bitcoin, 24 h: baselines B0-B4, candidate M1 and the scoring rules of the pass mark (QUI-81).

Text: docs/g5-pass-mark-v5.md. The candidates M2 and M3 and the live check are in models/g5_inputs.py.

Labels, band and smoothing are protocol `c4-slice-a-1` (crates/cpx-ledger/src/baseline.rs). Prices are the closes of
15-minute bars on one time grid; a missing bar is NaN and is never filled. Every value at an origin uses only closes
up to that origin, and a fitted model uses only outcomes that ended before the fit date.

Checked against 363 live 24 h forecasts of B0-B2 (24 Dec 2026): k and volatility agree to 1e-12. In 32 of 121 windows
one training outcome lies exactly on the band and rounding decides its class: the B1 chance then differs by 1/700.

This module has no command that opens the sealed period (from 1 Jan 2024): `load` refuses it unless `sealed=True`.
"""
from __future__ import annotations

import csv
import datetime as dt
import math
from pathlib import Path
from typing import Sequence

import numpy as np

BAR = 15 * 60 * 1000
DAY, HOURS_4, H24 = 96, 4, 96                 # in bars
ORIGIN_STEP = 24                              # one origin every 6 hours
TRAIN, MIN_TRAIN, EPS = {1: 30 * DAY, 7: 365 * DAY, 30: 365 * DAY}, 200, 0.01      # 7 and 30 days: research/g5_horizons.py only
UP, DOWN, NEUTRAL = 0, 1, 2
DEV_START = dt.datetime(2018, 1, 1, tzinfo=dt.timezone.utc)
SEALED_START = dt.datetime(2024, 1, 1, tzinfo=dt.timezone.utc)
BLOCK, DRAWS, SEED = 14 * 4, 10_000, 20261224  # 14 days of 6-hour origins
BASELINES = ("B0", "B1", "B2", "B3", "B4")
L2_GRID = (1.0, 10.0, 100.0, 1000.0)          # the penalty of M1 and of M3 is chosen from these, in development only
VOL_PRESENT = {1: 1.0, 7: 0.99, 30: 0.99}     # share of the 15-minute returns that a volatility needs
MIN_CALIBRATION = 500                         # fewer origins cannot pass the calibration rule


def ms(t: dt.datetime) -> int:
    return int(t.timestamp() * 1000)


# ---------------------------------------------------------------- prices

def load(paths: Sequence[Path], start: dt.datetime, end: dt.datetime, sealed: bool = False) -> tuple[np.ndarray, float]:
    """Closes of the bars that open in [start, end), NaN where missing, and the missing share.

    Several files are read one after the other. A row is (open time in ms, close, volume); volume 0 is a filled-in bar
    without a trade, so it is missing.
    """
    if end > SEALED_START and not sealed:
        raise PermissionError("the sealed period is closed")
    out = np.full((ms(end) - ms(start)) // BAR, np.nan)
    for path in paths:
        with open(path, newline="") as f:
            for t, close, volume in csv.reader(f):
                i, rest = divmod(int(t) - ms(start), BAR)
                if rest == 0 and 0 <= i < len(out) and float(volume) > 0 and float(close) > 0:
                    out[i] = float(close)
    return out, float(np.isnan(out).mean())


class History:
    """`close[i]` is the close of bar i. Index i as an origin means the end of bar i. `days` is the horizon; the test uses 1."""

    def __init__(self, close: np.ndarray, start: dt.datetime, days: int = 1):
        self.days, self.steps = days, days * DAY
        self.close, self.start_ms, n = close, ms(start), len(close)
        self.log = np.log(close)
        r = np.full(n, np.nan)
        r[1:] = np.diff(self.log)
        self.vol = {d: _rolling_sd(r, d * DAY, VOL_PRESENT[d]) for d in (1, 7, 30)}
        self.past = {d: _shifted(self.log, d * DAY) for d in (1, 7, 30)}      # return of the last d days
        self.future = np.full(n, np.nan)                                       # the outcome, one horizon later
        self.future[:-self.steps] = self.log[self.steps:] - self.log[:-self.steps]
        ends = self.start_ms + (np.arange(n) + 1) * BAR
        self.ends = ends
        self.origins = np.flatnonzero(ends % (ORIGIN_STEP * BAR) == 0)
        self.k, self.band, self.prior, self.up_share, self.n_train = self._band()
        z = self.future[self.origins]
        self.label = np.where(np.isnan(z) | np.isnan(self.band), -1,
                              np.where(z > self.band, UP, np.where(z < -self.band, DOWN, NEUTRAL)))

    def _band(self):
        """k from the hourly training origins of the training window whose outcome was known at the origin."""
        m, sq, window = len(self.origins), math.sqrt(self.steps), TRAIN[self.days]
        k, band, share, n_train = (np.full(m, np.nan) for _ in range(4))
        prior = np.full((m, 3), np.nan)
        sig = self.vol[self.days]
        for j, i in enumerate(self.origins):
            if i < window or np.isnan(sig[i]) or np.isnan(self.past[self.days][i]):
                continue
            o = np.arange(i - self.steps, i - window - 1, -HOURS_4)
            r, s = self.future[o], sig[o]
            ok = ~np.isnan(r) & ~np.isnan(s)
            r, s = r[ok], s[ok]
            if len(r) < MIN_TRAIN:
                continue
            k[j] = np.quantile(np.abs(r) / (s * sq), 1 / 3)
            up, down = int((r > k[j] * s * sq).sum()), int((r < -k[j] * s * sq).sum())
            c = np.array([up, down, len(r) - up - down]) + 1.0
            prior[j], share[j] = c / c.sum(), c[0] / (c[0] + c[1])
            band[j], n_train[j] = k[j] * sig[i] * sq, len(r)
        return k, band, prior, share, n_train

    def features(self, name: str) -> np.ndarray:
        """Inputs of a fitted model at each origin, from the past only."""
        i = self.origins
        ratio = np.log(self.vol[1][i] / self.vol[30][i])
        if name in ("B3", "B4"):
            return ratio[:, None]
        if name != "M1":
            raise KeyError(name)
        trend = [self.past[d][i] / (self.vol[30][i] * math.sqrt(d * DAY)) for d in (1, 7, 30)]
        with np.errstate(divide="ignore", invalid="ignore"):
            return np.column_stack([ratio, np.log(self.vol[7][i] / self.vol[30][i]), np.log(self.k), *trend, np.abs(trend[0]), self.calendar()])

    def calendar(self) -> np.ndarray:
        """Weekend share (Saturday and Sunday, UTC) of the next and of the last horizon, and the hour as three 0/1 inputs."""
        t, step, n = self.ends[self.origins], ORIGIN_STEP * BAR, self.steps // ORIGIN_STEP
        weekend = lambda x: ((x // 86_400_000 + 3) % 7 >= 5).astype(int)                # 1 Jan 1970 was a Thursday
        ahead, back = (sum(weekend(t + j * step) for j in r) / n for r in (range(n), range(-n, 0)))
        return np.column_stack([ahead, back, *(((t // 3_600_000) % 24 == h).astype(float) for h in (6, 12, 18))])


def _shifted(log: np.ndarray, n: int) -> np.ndarray:
    out = np.full(len(log), np.nan)
    out[n:] = log[n:] - log[:-n]
    return out


def _rolling_sd(r: np.ndarray, n: int, present: float = 1.0) -> np.ndarray:
    """Sample standard deviation of the returns that exist among the last n; NaN if fewer than `present` of them exist."""
    out = np.full(len(r), np.nan)
    if len(r) < n:
        return out
    x = np.nan_to_num(r)
    c1, c2, miss = (np.concatenate([[0.0], np.cumsum(v)]) for v in (x, x * x, np.isnan(r).astype(float)))
    s1, s2, gaps = (c[n:] - c[:-n] for c in (c1, c2, miss))
    have = np.maximum(n - gaps, 2)
    var = (s2 - s1 * s1 / have) / (have - 1)
    out[n - 1:] = np.where((gaps <= n * (1 - present) + 1e-9) & (var > 1e-18), np.sqrt(np.maximum(var, 0)), np.nan)
    return out


# ---------------------------------------------------------------- models

class Logistic:
    """Multinomial logistic regression with an L2 penalty on standardised inputs. Newton steps; no random part."""

    def __init__(self, l2: float, classes: int):
        self.l2, self.c = l2, classes

    def fit(self, x: np.ndarray, y: np.ndarray) -> "Logistic":
        self.mean, self.sd = x.mean(0), np.where(x.std(0) > 0, x.std(0), 1.0)
        a, c = self._design(x), self.c
        n, d = a.shape
        w, t = np.zeros((d, c)), np.eye(c)[y]
        pen = np.full(d, self.l2)
        pen[0] = 1e-6                                          # the constant is not penalised
        for _ in range(50):
            p = _softmax(a @ w)
            g = a.T @ (p - t) + pen[:, None] * w
            h = np.zeros((d * c, d * c))
            for i in range(c):
                for j in range(c):
                    v = p[:, i] * ((i == j) - p[:, j])
                    h[i * d:(i + 1) * d, j * d:(j + 1) * d] = (a * v[:, None]).T @ a + (np.diag(pen) if i == j else 0)
            step = np.linalg.solve(h, g.T.ravel()).reshape(c, d).T
            w = w - step
            if np.abs(step).max() < 1e-9:
                break
        self.w = w
        return self

    def _design(self, x: np.ndarray) -> np.ndarray:
        return np.column_stack([np.ones(len(x)), (x - self.mean) / self.sd])

    def predict(self, x: np.ndarray) -> np.ndarray:
        return _softmax(self._design(x) @ self.w)


def _softmax(z: np.ndarray) -> np.ndarray:
    e = np.exp(z - z.max(1, keepdims=True))
    return e / e.sum(1, keepdims=True)


def _smooth(p: np.ndarray) -> np.ndarray:
    """No chance below EPS, as in the live protocol."""
    return EPS + (1 - 3 * EPS) * p


def _onehot(c: np.ndarray) -> np.ndarray:
    return np.where(np.eye(3)[c] == 1, 1 - 2 * EPS, EPS)


def fit_dates(h: History, first_year: int) -> list[int]:
    last = dt.datetime.fromtimestamp(h.ends[-1] / 1000, dt.timezone.utc).year
    return [ms(dt.datetime(y, 1, 1, tzinfo=dt.timezone.utc)) for y in range(first_year, last + 1)]


def walk_forward(h: History, x: np.ndarray, y: np.ndarray, classes: int, l2: float, first_year: int = 2019) -> np.ndarray:
    """Fit on 1 January of each year with outcomes that ended before that date; forecast until the next fit."""
    t = h.ends[h.origins]
    usable = ~np.isnan(x).any(1) & np.isfinite(x).all(1)
    out = np.full((len(t), classes), np.nan)
    dates = fit_dates(h, first_year)
    for a, b in zip(dates, [*dates[1:], np.inf]):
        train = usable & (y >= 0) & (t + h.steps * BAR < a)
        use = usable & (t >= a) & (t < b)
        if train.sum() >= 300 and use.any() and len(np.unique(y[train])) == classes:
            out[use] = Logistic(l2, classes).fit(x[train], y[train]).predict(x[use])
    return out


def baseline(h: History, name: str) -> np.ndarray:
    m = len(h.origins)
    ready = ~np.isnan(h.band)
    out = np.full((m, 3), np.nan)
    if name == "B0":
        out[ready] = _onehot(np.full(ready.sum(), NEUTRAL))
    elif name == "B1":
        out = h.prior.copy()
    elif name == "B2":
        r, b = h.past[h.days][h.origins][ready], h.band[ready]
        out[ready] = _onehot(np.where(r > b, UP, np.where(r < -b, DOWN, NEUTRAL)))
    elif name in ("B3", "B4"):
        y = np.where(h.label < 0, -1, (h.label == NEUTRAL).astype(int))
        q = walk_forward(h, h.features(name), y, 2, 1.0)[:, 1]
        up = 0.5 if name == "B3" else h.up_share
        out = _smooth(np.column_stack([(1 - q) * up, (1 - q) * (1 - up), q]))
    else:
        raise KeyError(name)
    return out


def m1(h: History, l2: float) -> np.ndarray:
    return _smooth(walk_forward(h, h.features("M1"), h.label, 3, l2))


# ---------------------------------------------------------------- scores

def log_loss(p: np.ndarray, y: np.ndarray) -> np.ndarray:
    """Per origin; NaN without a forecast or an outcome."""
    return np.where(y < 0, np.nan, -np.log(p[np.arange(len(y)), np.maximum(y, 0)]))


def direction_loss(p: np.ndarray, y: np.ndarray) -> np.ndarray:
    """Log loss of UP against DOWN, only where the outcome is a move."""
    q = p[:, UP] / (p[:, UP] + p[:, DOWN])
    return np.where(y == UP, -np.log(q), np.where(y == DOWN, -np.log(1 - q), np.nan))


def bootstrap(gain: np.ndarray, block: int = BLOCK, draws: int = DRAWS, seed: int = SEED) -> tuple[float, float, float]:
    """(mean, standard error, one-sided p) of a gain on the full 6-hour grid of the period; NaN = origin not present.

    Blocks start at any grid step and wrap; the last block is cut to the length of the period.
    """
    n, ok = len(gain), ~np.isnan(gain)
    if ok.sum() < 2 or n < 2 * block:
        return math.nan, math.nan, 1.0
    real = float(gain[ok].mean())
    twice = np.concatenate([np.where(ok, gain, 0.0)] * 2)
    count = np.concatenate([ok.astype(float)] * 2)
    cg, cn = (np.concatenate([[0.0], np.cumsum(v)]) for v in (twice, count))
    full, rest = divmod(n, block)
    lengths = np.array([block] * full + ([rest] if rest else []))
    starts = np.random.default_rng(seed).integers(0, n, size=(draws, len(lengths)))
    total = (cg[starts + lengths] - cg[starts]).sum(1)
    present = (cn[starts + lengths] - cn[starts]).sum(1)
    drawn = np.where(present > 0, total / np.maximum(present, 1), real)
    p = (1 + int((drawn - real >= real).sum())) / (draws + 1)
    return real, float(drawn.std(ddof=1)), p


def holm(p: Sequence[float]) -> list[float]:
    order = sorted(range(len(p)), key=lambda i: p[i])
    out, high = [0.0] * len(p), 0.0
    for rank, i in enumerate(order):
        high = max(high, min(1.0, (len(p) - rank) * p[i]))
        out[i] = high
    return out


def calibration(p: np.ndarray, y: np.ndarray, groups: int = 5) -> list[float]:
    """For each class: mean absolute difference between forecast and frequency over equal groups.

    Sorted by the forecast; equal forecasts keep the order of time. If the number of origins is not a multiple of five,
    the first groups get one more. The five differences count the same. Too few origins: infinite, so the rule fails.
    """
    ok = (y >= 0) & ~np.isnan(p).any(1)
    if ok.sum() < MIN_CALIBRATION:
        return [math.inf] * 3
    out = []
    for c in range(3):
        order = np.argsort(p[ok, c], kind="stable")
        q, hit = p[ok, c][order], (y[ok] == c)[order]
        out.append(float(np.mean([abs(a.mean() - b.mean()) for a, b in zip(np.array_split(q, groups), np.array_split(hit, groups))])))
    return out


def judge(candidates: dict[str, np.ndarray | None], base: dict[str, np.ndarray], reference: str, y: np.ndarray,
          parts: dict[str, np.ndarray], used: dict[str, np.ndarray]) -> dict[str, dict]:
    """The pass rule. `parts[name]` numbers the three parts of the period, `used[name]` marks its grid steps."""
    res: dict[str, dict] = {}
    for name, p in candidates.items():
        if p is None:
            res[name] = {"p": 1.0, "p_direction": 1.0, "scored": False}
            continue
        w = used[name]
        both = w & (y >= 0) & ~np.isnan(p).any(1)
        for b in base.values():
            both &= ~np.isnan(b).any(1)
        yy = np.where(both, y, -1)
        loss = {k: log_loss(v, yy)[w] for k, v in {**base, name: p}.items()}
        mean = {k: float(np.nanmean(v)) for k, v in loss.items()}
        gain = loss[reference] - loss[name]
        g, se, pv = bootstrap(gain)
        dg, _, dp = bootstrap(math.log(2) - direction_loss(p, yy)[w])
        part = parts[name][w]
        by_part = [float(np.nanmean(gain[part == i])) if (~np.isnan(gain[part == i])).any() else math.nan for i in range(3)]
        res[name] = {"scored": True, "n": int(both.sum()), "loss": mean, "gain": g, "se": se, "p": pv, "by_part": by_part, "gains": gain,
                     "calibration": calibration(p[w], yy[w]), "gain_direction": dg, "p_direction": dp}
    names = list(res)
    for n, a, d in zip(names, holm([res[n]["p"] for n in names]), holm([res[n]["p_direction"] for n in names])):
        r = res[n]
        r["p_holm"], r["p_direction_holm"] = a, d
        r["rules"] = {} if not r["scored"] else {
            "luck": a <= 0.05,
            "size": r["gain"] >= 0.01 * r["loss"][reference],
            "every_baseline": all(r["loss"][n] < r["loss"][b] for b in base),
            "two_of_three_parts": sum(x > 0 for x in r["by_part"]) >= 2,
            "calibration": max(r["calibration"]) <= 0.05}
        r["pass"] = r["scored"] and all(r["rules"].values())
        r["pass_direction"] = bool(r["pass"] and d <= 0.05 and r["gain_direction"] > 0)
    return res
