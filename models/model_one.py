"""Model 1 live (owner decisions 176 and 178, 25 Dec 2026): the size of the Bitcoin move in the next 24 hours.

Usage: python -m models.model_one <ledger-root>      (stores M1 and its reference B3 for the newest origin, Bitcoin only)

M1 passed the history test of docs/g5-pass-mark-v5.md (docs/g5-result.md): better chances for UP / DOWN / NEUTRAL than B3,
with no advantage for the direction. This file repeats the formulas of `models/g5_history.py` with the standard library
only. Nothing is learned here: `model_one.json` holds the fit of each year, made by `research/fit_model_one.py`.
Rules of the live check: docs/model-one-live.md.

As in the test there is one forecast every 6 hours (00, 06, 12, 18 UTC). k and the band come from the B1 forecast of the
same origin. Only closed bars that end at or before the origin are read. If too many are missing, a `no_prediction`
event is written, never a guess. The page data calculates the same range for the other coins, for the graph only.
"""
from __future__ import annotations

import datetime as dt
import json
import math
import statistics
import sys
import time
from pathlib import Path
from typing import Any, Callable

from models.challengers import CLASSES, HOUR_MS, INTERVAL_MS, PROTOCOL, SOURCE, append, iso, read_bars, read_jsonl
from models.price_stats import BASE_MODEL, FRESH_MS, quantiles

MODEL, REFERENCE, HORIZON = "M1-move-size", "B3-volatility", "24h"
SETTINGS = Path(__file__).with_name("model_one.json")
STEP_MS, DAY_MS, DAY = 6 * HOUR_MS, 24 * HOUR_MS, 96      # DAY in bars
PRESENT = {1: 1.0, 7: 0.99, 30: 0.99}                     # share of the 15-minute returns that a volatility needs
EPS = 0.01


def volatility(bars: dict[int, float], origin: int, days: int) -> float:
    n = days * DAY
    r = [math.log(b / a) for i in range(n) if (b := bars.get(origin - i * INTERVAL_MS)) and (a := bars.get(origin - (i + 1) * INTERVAL_MS))]
    if n - len(r) > n * (1 - PRESENT[days]) + 1e-9:
        raise ValueError(f"only {len(r)} of {n} price steps in the last {days} days")
    if (sd := statistics.stdev(r)) <= 1e-9:
        raise ValueError(f"the price did not move in the last {days} days")
    return sd


def weekend(ms: int) -> int:
    return int((ms // DAY_MS + 3) % 7 >= 5)               # Saturday and Sunday, UTC


def inputs(bars: dict[int, float], origin: int, k: float) -> list[float]:
    """The 12 inputs of M1, in the order of `History.features`. The first one is the only input of B3."""
    if origin % STEP_MS or not k > 0:
        raise ValueError("no forecast of model 1 for this hour")
    v = {d: volatility(bars, origin, d) for d in PRESENT}
    trend = []
    for d in PRESENT:
        a, b = bars.get(origin - d * DAY_MS), bars.get(origin)
        if not a or not b:
            raise ValueError(f"the price of {d} days before is missing")
        trend.append(math.log(b / a) / (v[30] * math.sqrt(d * DAY)))
    return [math.log(v[1] / v[30]), math.log(v[7] / v[30]), math.log(k), *trend, abs(trend[0]),
            sum(weekend(origin + j * STEP_MS) for j in range(4)) / 4, sum(weekend(origin - j * STEP_MS) for j in range(1, 5)) / 4,
            *(float(origin // HOUR_MS % 24 == h) for h in (6, 12, 18))]


def logistic(part: dict[str, Any], x: list[float]) -> list[float]:
    z = [1.0] + [(v - m) / s for v, m, s in zip(x, part["mean"], part["sd"], strict=True)]
    raw = [sum(a * row[c] for a, row in zip(z, part["w"], strict=True)) for c in range(len(part["w"][0]))]
    e = [math.exp(r - max(raw)) for r in raw]
    return [v / sum(e) for v in e]


def fit_of(settings: dict[str, Any], origin: int) -> tuple[str, dict[str, Any]]:
    """The fit of the year of the origin. Until a new one is in place, the newest older fit goes on; its name shows it."""
    year = dt.datetime.fromtimestamp(origin / 1000, dt.timezone.utc).year
    best = max((y for y in map(int, settings["fits"]) if y <= year), default=None)
    if best is None:
        raise ValueError(f"no settings for {year}")
    return f"{settings['version']}-{best}", settings["fits"][str(best)]


def forecast(settings: dict[str, Any], bars: dict[int, float], base: dict[str, Any]) -> dict[str, Any]:
    """Chances and price range of M1, and the chances of B3, for the origin of a 24-hour B1 forecast."""
    x = inputs(bars, base["origin_ms"], base["k"])
    version, fit = fit_of(settings, base["origin_ms"])
    smooth = lambda p: [round(EPS + (1 - 3 * EPS) * v, 8) for v in p]
    calm = logistic(fit["B3"], x[:1])[1]
    probs = smooth(logistic(fit["M1"], x))
    return {"version": version, "probs": probs, "quantiles": [round(q, 8) for q in quantiles(probs, base["band"])],
            "reference": smooth([(1 - calm) / 2, (1 - calm) / 2, calm])}


def main(argv: list[str], clock: Callable[[], int] = lambda: int(time.time() * 1000)) -> int:
    root, asset, now = Path(argv[1]), "BTC", clock()
    rows = [f for f in read_jsonl(root / "forecasts" / asset) if f["horizon"] == HORIZON]
    origin = max((f["origin_ms"] for f in rows), default=1)
    at = {f["model"]: f for f in rows if f["origin_ms"] == origin}
    base = at.get(BASE_MODEL)
    if origin % STEP_MS or not base or MODEL in at or not 0 <= now - origin <= FRESH_MS:
        print(f"{asset}: {MODEL} nothing to do (only at 00, 06, 12 and 18 UTC, once, at most 45 min later)")
        return 0
    try:
        f = forecast(json.loads(SETTINGS.read_text()), read_bars(root, asset), base)
    except ValueError as e:
        old = read_jsonl(root / "events")
        if not any(o.get("type") == "no_prediction" and MODEL in o.get("models", []) and o.get("origin") == iso(origin) for o in old):
            append(root / "events" / f"{iso(now)[:7]}.jsonl", [{"at": iso(now), "type": "no_prediction", "asset": asset,
                                                                "origin": iso(origin), "models": [MODEL, REFERENCE], "reason": str(e)}])
        print(f"{asset}: {MODEL} NO_PREDICTION ({e})")
        return 0
    row = {"origin_ms": origin, "origin_utc": iso(origin), "data_cutoff_utc": iso(origin), "created_at": iso(now), "asset": asset,
           "source": SOURCE, "horizon": HORIZON, "n_bars": base["n_bars"], "target_utc": base["target_utc"], "classes": CLASSES,
           "k": base["k"], "sigma": base["sigma"], "band": base["band"], "n_train": base["n_train"], "protocol": PROTOCOL,
           "model_version": f["version"], "experimental": True}
    append(root / "forecasts" / asset / f"{iso(origin)[:7]}.jsonl",
           [{**row, "model": MODEL, "probs": f["probs"], "quantiles": f["quantiles"]}, {**row, "model": REFERENCE, "probs": f["reference"]}])
    print(f"{asset}: {MODEL} forecast written ({f['version']})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
