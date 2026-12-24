"""Q1: short-term model from past prices only (owner decision 99, 24 Dec 2026). A test: the app marks it "test".

Usage: python -m models.price_stats <ledger-root> [asset]      (stores the forecasts of the newest origin)

The page data (`models/page_data.py`) calculates the same forecast for the graph, so the line exists from the first day.

  24h      volatility model (HAR type): calm hours follow calm hours. A logistic regression on volatility and time.
  1h, 4h   small decision trees on volatility, time and the last price moves.

The settings in `price_stats.json` were learned by `research/train_price_stats.py` from Bitcoin prices of 2017 to 2023 only
and are frozen: nothing is learned here. The learning prices are from Bitstamp, the live prices from Hyperliquid;
all inputs are ratios, but the live record must show if this works. Band, k and sigma come from the B1 forecast of the same origin, so the labels are
the same as for every other model. Only closed bars that end at or before the origin are read. If too many bars are missing,
a `no_prediction` event is written, never a guess.
"""
from __future__ import annotations

import json
import math
import sys
import time
from pathlib import Path
from statistics import NormalDist
from typing import Any, Callable

from models.challengers import CLASSES, HOUR_MS, INTERVAL_MS, PROTOCOL, SOURCE, append, iso, read_bars, read_jsonl

MODEL = "Q1-price-stats"
BASE_MODEL = "B1-class-prior"
SETTINGS = Path(__file__).with_name("price_stats.json")
HOURS = {"1h": 1, "4h": 4, "24h": 24}
VOL_HOURS = (3, 6, 72, 168, 720)
MOVE_HOURS = (1, 2, 4, 12, 24, 72, 168, 720)
MIN_SHARE = 0.95         # share of the 15-minute returns that must exist inside each window
FRESH_MS = 45 * 60_000
MIN_PROB = 0.01


def volatility(bars: dict[int, float], origin: int, hours: int) -> float:
    n = hours * 4
    r = [math.log(b / a) for i in range(n) if (b := bars.get(origin - i * INTERVAL_MS)) and (a := bars.get(origin - (i + 1) * INTERVAL_MS))]
    if len(r) < MIN_SHARE * n:
        raise ValueError(f"only {len(r)} of {n} price steps in the last {hours} hours")
    return math.sqrt(sum(x * x for x in r) / len(r)) + 1e-6


def inputs(bars: dict[int, float], origin: int, k: float, sigma: float) -> list[float]:
    """The first 13 numbers are volatility and time, the last 8 are price moves. The order is part of the frozen settings."""
    if not (k > 0 and sigma > 0) or origin % HOUR_MS:
        raise ValueError("no valid band for this origin")
    day = volatility(bars, origin, 24)
    out = [math.log(volatility(bars, origin, h) / day) for h in VOL_HOURS] + [math.log(k)]
    hour, weekday = origin // HOUR_MS % 24, (origin // (24 * HOUR_MS) + 3) % 7          # Monday = 0, UTC
    for turns in (1, 2):
        angle = 2 * math.pi * turns * hour / 24
        out += [math.sin(angle), math.cos(angle)]
    out += [float(weekday >= 5), float(weekday == 4), float(weekday == 6)]
    for h in MOVE_HOURS:
        a, b = bars.get(origin - h * HOUR_MS), bars.get(origin)
        if not a or not b:
            raise ValueError(f"the price of {h} hours before is missing")
        out.append(max(-6.0, min(6.0, math.log(b / a) / (sigma * math.sqrt(4 * h)))))
    return out


def softmax(raw: list[float]) -> list[float]:
    top = max(raw)
    e = [math.exp(x - top) for x in raw]
    p = [x / sum(e) for x in e]
    return [(1 - 3 * MIN_PROB) * x + MIN_PROB for x in p]


def leaf(tree: list[list[float]], x: list[float]) -> float:
    """A node is [input, limit, left, right]; a leaf is [value]. An input equal to the limit goes left."""
    node = tree[0]
    while len(node) > 1:
        node = tree[int(node[2] if x[int(node[0])] <= node[1] else node[3])]
    return node[0]


def predict(part: dict[str, Any], x: list[float]) -> list[float]:
    """UP / DOWN / NEUTRAL."""
    if part["kind"] == "logistic":
        z = [(v - m) / s for v, m, s in zip(x, part["mean"], part["scale"])]
        return softmax([b + sum(w * v for w, v in zip(row, z)) for b, row in zip(part["intercept"], part["weights"])])
    return softmax([b + sum(leaf(t, x) for t in trees) for b, trees in zip(part["base"], part["trees"])])


def quantiles(probs: list[float], band: float) -> list[float]:
    """The 10% to 90% log returns of the bell curve that has exactly these chances for up, down and flat."""
    n = NormalDist()
    high, low = n.inv_cdf(1 - probs[0]), n.inv_cdf(probs[1])
    spread = 2 * band / (high - low)
    return [band - high * spread + spread * n.inv_cdf(q / 10) for q in range(1, 10)]


def forecast(settings: dict[str, Any], bars: dict[int, float], base: dict[str, Any]) -> dict[str, Any]:
    """Chances and price range for the origin and horizon of a B1 forecast. ValueError when prices are missing."""
    x = inputs(bars, base["origin_ms"], base["k"], base["sigma"])
    probs = [round(p, 6) for p in predict(settings["horizons"][base["horizon"]], x)]
    return {"probs": probs, "quantiles": [round(q, 8) for q in quantiles(probs, base["band"])]}


def main(argv: list[str], clock: Callable[[], int] = lambda: int(time.time() * 1000)) -> int:
    root, asset, now = Path(argv[1]), argv[2] if len(argv) > 2 else "BTC", clock()
    if asset != "BTC":
        print(f"{asset}: {MODEL} is for BTC only")
        return 0
    rows = read_jsonl(root / "forecasts" / asset)
    if not rows:
        print(f"{asset}: {MODEL} nothing to do")
        return 0
    origin = max(f["origin_ms"] for f in rows)
    at = [f for f in rows if f["origin_ms"] == origin]
    done = {f["horizon"] for f in at if f["model"] == MODEL}
    todo = [f for f in at if f["model"] == BASE_MODEL and f["horizon"] in HOURS and f["horizon"] not in done]
    if not todo or not 0 <= now - origin <= FRESH_MS:
        print(f"{asset}: {MODEL} nothing to do (complete, or the origin is older than 45 min)")
        return 0
    settings, bars, made = json.loads(SETTINGS.read_text()), read_bars(root, asset), []
    try:
        for base in todo:
            made.append({"origin_ms": origin, "origin_utc": iso(origin), "data_cutoff_utc": iso(origin), "created_at": iso(now),
                         "asset": asset, "source": SOURCE, "horizon": base["horizon"], "n_bars": base["n_bars"],
                         "target_utc": base["target_utc"], "model": MODEL, "classes": CLASSES, **forecast(settings, bars, base), "k": base["k"],
                         "sigma": base["sigma"], "band": base["band"], "n_train": base["n_train"], "protocol": PROTOCOL,
                         "model_version": settings["version"], "experimental": True})
    except ValueError as e:
        old = read_jsonl(root / "events")
        if not any(o.get("type") == "no_prediction" and MODEL in o.get("models", []) and o.get("asset") == asset and o.get("origin") == iso(origin) for o in old):
            append(root / "events" / f"{iso(now)[:7]}.jsonl", [{"at": iso(now), "type": "no_prediction", "asset": asset,
                                                                "origin": iso(origin), "models": [MODEL], "reason": str(e)}])
        print(f"{asset}: {MODEL} NO_PREDICTION ({e})")
        return 0
    append(root / "forecasts" / asset / f"{iso(origin)[:7]}.jsonl", made)
    print(f"{asset}: {MODEL} {len(made)} forecasts written")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
