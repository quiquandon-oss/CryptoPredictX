"""Wider test range after a decision of the US central bank (owner decisions 191 and 192, 25 Dec 2026). Bitcoin only.

Usage: python -m models.fed_range <ledger-root>      (stores the 1-hour and 4-hour range for the newest origin)

Chronos does not know the date of a decision, and its range was too narrow after most of them (docs/fed-range.md).
Only when a decision falls inside a forecast, this file stores that Chronos forecast again with a wider range: the
middle stays, and each distance to the middle is multiplied by a fixed factor. It gives no direction. It is a test: the
Chronos forecast itself, the cone in the app and the results do not change.

The dates are the last days of the planned meetings, from federalreserve.gov/monetarypolicy/fomccalendars.htm, read
25 Dec 2026. The decision comes at 14:00 New York time. The meeting of 26 and 27 October 2027 is not in the list: it is about
strategy and has no decision (press release of 12 November 2026). Add the other dates of 2028 before the last one passes.
"""
from __future__ import annotations

import datetime as dt
import sys
import time
from pathlib import Path
from typing import Any, Callable

from models.challengers import HOUR_MS, LEVELS, MODELS, append, class_probs, iso, read_jsonl
from models.price_stats import FRESH_MS

MODEL, BASE = "F1-fed-range", MODELS["chronos"]
VERSION = "fed-range-v1"
FACTOR = {"1h": 1.6, "4h": 1.5}      # best factor on the 47 planned decisions of 2018 to 2023: research/fed_range.py
DECISIONS = ("2027-01-27T19:00:00Z", "2027-03-17T18:00:00Z", "2027-04-28T18:00:00Z", "2027-06-09T18:00:00Z",
             "2027-07-28T18:00:00Z", "2027-09-15T18:00:00Z", "2027-11-17T19:00:00Z", "2028-01-26T19:00:00Z")
TIMES = [int(dt.datetime.fromisoformat(d.replace("Z", "+00:00")).timestamp() * 1000) for d in DECISIONS]


def decision(origin: int, horizon: str) -> int | None:
    """The decision inside a forecast, or None. A decision at the start counts, one at the end does not."""
    return next((t for t in TIMES if origin <= t < origin + int(horizon[:-1]) * HOUR_MS), None) if horizon in FACTOR else None


def wider(quantiles: list[float], factor: float) -> list[float]:
    middle = quantiles[4]
    return [round(middle + factor * (q - middle), 8) for q in quantiles]


def main(argv: list[str], clock: Callable[[], int] = lambda: int(time.time() * 1000)) -> int:
    root, asset, now = Path(argv[1]), "BTC", clock()
    if now > TIMES[-1]:
        print("::warning::the list of US central bank decisions has ended: add the next year in models/fed_range.py")
    rows = read_jsonl(root / "forecasts" / asset)
    origin = max((f["origin_ms"] for f in rows), default=0)
    at = {(f["model"], f["horizon"]): f for f in rows if f["origin_ms"] == origin}
    todo = [h for h in FACTOR if decision(origin, h) and (MODEL, h) not in at]
    if not todo or not 0 <= now - origin <= FRESH_MS:
        print(f"{asset}: {MODEL} nothing to do")
        return 0
    made, missing = [], []
    for h in todo:
        base = at.get((BASE, h))
        if not base:
            missing.append(h)
            continue
        q = wider(base["quantiles"], FACTOR[h])
        keep = ("origin_ms", "origin_utc", "data_cutoff_utc", "asset", "source", "horizon", "n_bars", "target_utc", "classes", "k", "sigma",
                "band", "n_train", "protocol")
        made.append({**{k: base[k] for k in keep}, "created_at": iso(now), "model": MODEL, "probs": class_probs(q, base["band"]),
                     "quantile_levels": LEVELS, "quantiles": q, "model_version": VERSION, "base_model": BASE, "factor": FACTOR[h],
                     "decision_utc": iso(decision(origin, h)), "experimental": True})
    append(root / "forecasts" / asset / f"{iso(origin)[:7]}.jsonl", made)
    if missing:
        reason = f"no Chronos forecast for {' and '.join(missing)}"
        old = read_jsonl(root / "events")
        if not any(o.get("type") == "no_prediction" and MODEL in o.get("models", []) and o.get("origin") == iso(origin) for o in old):
            append(root / "events" / f"{iso(now)[:7]}.jsonl", [{"at": iso(now), "type": "no_prediction", "asset": asset,
                                                                "origin": iso(origin), "models": [MODEL], "reason": reason}])
        print(f"{asset}: {MODEL} NO_PREDICTION ({reason})")
    print(f"{asset}: {MODEL} {len(made)} ranges written")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
