"""G5 history test: the inputs of M2 (TimesFM) and M3 (five raw sources), and the live check (QUI-81).

Text: docs/g5-pass-mark-v5.md, sections 2a, 3, 5 and 5a. The scoring rules are in models/g5_history.py.
Nothing here reads the internet or opens the sealed period.
"""
from __future__ import annotations

import csv
import datetime as dt
import math
from pathlib import Path
from typing import Sequence

import numpy as np

from models import g5_history as g
from models.challengers import class_probs

DAY_MS = 86_400_000
FIRST_DAY = dt.date(2012, 1, 1)
CARRY = 5                      # a missing day keeps the last value for 5 days at most
SPANS = (5, 30)                # each source gives two inputs
REF_DAYS, MIN_REF, LIMIT = 365, 120, 3.0
# file name: (what is measured, days and hours after 00:00 UTC of day D from which the value of D may be used)
#   log = change of the logarithm   diff = plain change   meanlog = mean of the logarithm
SOURCES: dict[str, tuple[str, int, int]] = {
    "eurusd": ("log", 1, 0),
    "y2": ("diff", 1, 12),
    "y10": ("diff", 1, 12),
    "gpr": ("meanlog", 9, 0),
    "usdt_cap": ("log", 2, 0),
}
CONTEXT, MIN_CONTEXT = 1024, 256        # 15-minute closes given to TimesFM, as live


# ---------------------------------------------------------------- raw sources (M3)

def read_daily(paths: Sequence[Path], last: dt.date) -> np.ndarray:
    """One value per calendar day from FIRST_DAY to `last`; NaN = no value. Lines are `YYYY-MM-DD,value`."""
    out = np.full((last - FIRST_DAY).days + 1, np.nan)
    for path in paths:
        with open(path, newline="") as f:
            for day, value in csv.reader(f):
                i = (dt.date.fromisoformat(day) - FIRST_DAY).days
                if 0 <= i < len(out):
                    out[i] = float(value)
    return out


def carried(x: np.ndarray) -> np.ndarray:
    """The last value of the days D-5 to D."""
    out = x.copy()
    for back in range(1, CARRY + 1):
        old = np.full(len(x), np.nan)
        old[back:] = x[:-back]
        out = np.where(np.isnan(out), old, out)
    return out


def measured(x: np.ndarray, kind: str, span: int) -> np.ndarray:
    """The change (or mean) over `span` calendar days up to and including day D."""
    if kind != "diff":
        x = np.log(np.where(x > 0, x, np.nan))             # zero or less is no value
    now = carried(x)
    if kind != "meanlog":
        out = np.full(len(x), np.nan)
        out[span:] = now[span:] - now[:-span]
        return out
    ok = ~np.isnan(x)
    total, count = (np.concatenate([[0.0], np.cumsum(v)]) for v in (np.where(ok, x, 0.0), ok.astype(float)))
    out = np.full(len(x), np.nan)
    s, c = total[span:] - total[:-span], count[span:] - count[:-span]
    out[span - 1:] = np.where(c >= math.ceil(span / 2), s / np.maximum(c, 1), np.nan)
    return np.where(np.isnan(now), np.nan, out)


def against_past(v: np.ndarray, observed: np.ndarray) -> np.ndarray:
    """(v[D] - mean) / sample sd of the 365 days before D, D itself excluded; only days with a new raw value count."""
    out = np.full(len(v), np.nan)
    for d in np.flatnonzero(~np.isnan(v)):
        a = max(0, d - REF_DAYS)
        w = v[a:d][observed[a:d]]
        w = w[~np.isnan(w)]
        if len(w) >= MIN_REF and (sd := w.std(ddof=1)) > 1e-12:
            out[d] = min(LIMIT, max(-LIMIT, (v[d] - w.mean()) / sd))
    return out


def source_inputs(raw: dict[str, np.ndarray], origins_ms: np.ndarray) -> tuple[np.ndarray, dict[str, float]]:
    """10 inputs per origin, and the share of origins where a source had no value and counts as 0."""
    cols, missing = [], {}
    start = int(dt.datetime(FIRST_DAY.year, 1, 1, tzinfo=dt.timezone.utc).timestamp() * 1000)
    for name, (kind, days, hours) in SOURCES.items():
        day = (origins_ms - start - days * DAY_MS - hours * 3_600_000) // DAY_MS       # newest day that may be used
        for span in SPANS:
            z = against_past(measured(raw[name], kind, span), ~np.isnan(raw[name]))
            v = np.where((day >= 0) & (day < len(z)), z[np.clip(day, 0, len(z) - 1)], np.nan)
            missing[f"{name}_{span}"] = float(np.isnan(v).mean())
            cols.append(np.nan_to_num(v))
    return np.column_stack(cols), missing


def m3(h: g.History, inputs: np.ndarray, l2: float) -> np.ndarray:
    """The same regression as M1, with the 10 source inputs added."""
    return g._smooth(g.walk_forward(h, np.column_stack([h.features("M1"), inputs]), h.label, 3, l2))


# ---------------------------------------------------------------- TimesFM (M2)

def context(close: np.ndarray, i: int) -> np.ndarray | None:
    """Up to 1,024 closes without a gap that end at bar i; None if fewer than 256."""
    w = close[max(0, i - CONTEXT + 1):i + 1]
    gaps = np.flatnonzero(np.isnan(w))
    w = w[gaps[-1] + 1:] if len(gaps) else w
    return w if len(w) >= MIN_CONTEXT else None


def timesfm_chances(h: g.History, quantiles: np.ndarray) -> np.ndarray:
    """The nine 24-hour quantiles of the log return become three chances with the live code and the band of the baselines."""
    out = np.full((len(h.origins), 3), np.nan)
    for j in np.flatnonzero(~np.isnan(quantiles).any(1) & ~np.isnan(h.band)):
        out[j] = class_probs([float(q) for q in quantiles[j]], float(h.band[j]))
    return out


def m2(p1: np.ndarray, timesfm: np.ndarray) -> np.ndarray:
    """Half M1, half TimesFM. The share is fixed and not learned: TimesFM may know the prices of the development period."""
    return (p1 + timesfm) / 2


# ---------------------------------------------------------------- live confirmation

def live_check(live: np.ndarray, history: np.ndarray, days: int) -> dict[str, float | bool | str]:
    """Section 5. `live` and `history` hold one gain per 6-hour grid step; NaN = no forecast in time or no outcome."""
    steps, need = days * 4, days * 4 * 9 // 10
    if days not in (30, 60) or len(live) != steps:
        raise ValueError("one look at day 30, one extension to day 60")
    present = int((~np.isnan(live)).sum())
    if present < need:
        return {"pass": False, "why": "too few forecasts", "present": present, "needed": need}
    windows = [history[a:a + steps] for a in range(0, len(history) - steps + 1, steps)]        # side by side; the rest is cut
    means = [float(np.nanmean(w)) for w in windows if (~np.isnan(w)).sum() >= need]
    if len(means) < 3:
        return {"pass": False, "why": "too few history windows", "windows": len(means)}
    past, se, _ = g.bootstrap(history)
    now, s = float(np.nanmean(live)), float(np.std(means, ddof=1))
    limit = past - 1.96 * math.sqrt(se * se + s * s)
    return {"pass": now > 0 and now >= limit, "why": "", "present": present, "live": now, "history": past, "se": se, "s": s,
            "windows": len(means), "limit": limit}


def long_check(live: np.ndarray, history: np.ndarray, days: int) -> dict[str, float | bool | str]:
    """Section 5a: the reports after the first check. `live` holds every 6-hour step since the first live origin.

    The first check is done again here on the first 30 days, then on the first 60. If both fail, there is no report.
    `long_term` can be true at day 180 and 365 only. The blocks of 14 days take the overlap of the forecasts into account.
    """
    if days not in (90, 180, 365) or len(live) != days * 4:
        raise ValueError("reports at day 90, 180 and 365")
    first = next((d for d in (30, 60) if live_check(live[:d * 4], history, d)["pass"]), None)
    if first is None:
        return {"long_term": False, "why": "the first check failed"}
    present, need = int((~np.isnan(live)).sum()), math.ceil(days * 4 * .9)
    now, se, _ = g.bootstrap(live)
    past, past_se, _ = g.bootstrap(history)
    low, limit = now - 1.96 * se, past - 1.96 * math.hypot(se, past_se)
    proven = present >= need and low > 0 and now >= limit
    return {"long_term": bool(days >= 180 and proven), "why": "", "first_check": first, "scheduled": days * 4, "present": present, "needed": need, "separate_days": days,
            "live": now, "se": se, "low": low, "high": now + 1.96 * se, "history": past, "limit": limit}
