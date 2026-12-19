"""Slice B step 1: Chronos-3 and TimesFM 2.5 challengers (protocol c4-slice-a-1).

Usage: python -m models.challengers <ledger-root> [asset]

For the latest hourly origin that already has baseline forecasts (written by
`cpx-forecast`, so the 45-minute freshness rule and the training-only band
are already applied), this script:

1. builds the model input from the stored closed 15-minute bars that end at
   the origin (no bar after the origin is read);
2. runs both models once (`models.worker.ModelRuntime`);
3. turns each model's decile forecast of the log return into UP / DOWN /
   NEUTRAL probabilities with the SAME band as the baselines;
4. appends challenger forecasts per horizon to
   `forecasts/<asset>/<YYYY-MM>.jsonl`: C1 Chronos and C2 TimesFM, each
   independently, and C3 (EXPERIMENTAL equal-weight mix) only when both
   succeeded. No model is promoted or selected.

Outcomes are resolved by `cpx-forecast` like any other forecast.
A component failure writes a `no_prediction` event for that component (and
for C3) and no forecast for it; the other component is still written and is
never used in its place.
"""
from __future__ import annotations

import csv
import json
import math
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

INTERVAL_MS = 15 * 60 * 1000
HOUR_MS = 3_600_000
EPS = 0.01
CLASSES = ["UP", "DOWN", "NEUTRAL"]
LEVELS = [0.1, 0.2, 0.3, 0.4, 0.5, 0.6, 0.7, 0.8, 0.9]
CONTEXT_BARS = 1024
SOURCE = "hyperliquid-perp"
PROTOCOL = "c4-slice-a-1"
MODELS = {
    "chronos": "C1-chronos3-tiny",
    "timesfm": "C2-timesfm2.5",
    "combined": "C3-chronos+timesfm-equal",
}


def iso(ms: int) -> str:
    return datetime.fromtimestamp(ms / 1000, tz=timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def cdf(x: float, q: list[float]) -> float:
    """Piecewise-linear CDF through the decile points (LEVELS, q).

    Beyond the outer deciles the slope of the outer segment is extended and
    the result is clamped to [0, 1]. A flat segment is treated as a step.
    """
    if any(b < a for a, b in zip(q, q[1:])):
        raise ValueError("quantiles must be non-decreasing")
    pts = list(zip(q, LEVELS))
    at = [level for v, level in pts if v == x]
    if at:
        return max(at)
    if x <= pts[0][0]:
        (x0, p0), (x1, p1) = pts[0], pts[1]
    elif x >= pts[-1][0]:
        (x0, p0), (x1, p1) = pts[-2], pts[-1]
    else:
        for (x0, p0), (x1, p1) in zip(pts, pts[1:]):
            if x0 <= x <= x1:
                break
    if x1 == x0:
        return min(1.0, max(0.0, p1 if x >= x1 else p0))
    return min(1.0, max(0.0, p0 + (p1 - p0) * (x - x0) / (x1 - x0)))


def class_probs(q: list[float], band: float) -> list[float]:
    """UP / DOWN / NEUTRAL with the baseline band; smoothed so each >= EPS."""
    down = cdf(-band, q)
    up = 1.0 - cdf(band, q)
    neutral = max(0.0, 1.0 - up - down)
    raw = [up, down, neutral]
    total = sum(raw)
    raw = [p / total for p in raw]
    return [(1.0 - 3 * EPS) * p + EPS for p in raw]


def read_bars(root: Path, asset: str) -> dict[int, float]:
    """close by bar END time (open_time + 15m), from the append-only ledger."""
    out: dict[int, float] = {}
    for p in sorted((root / "candles" / SOURCE / asset / "15m").glob("*.csv")):
        with p.open(newline="") as f:
            for row in csv.DictReader(f):
                out[int(row["open_time_ms"]) + INTERVAL_MS] = float(row["close"])
    return out


def read_jsonl(d: Path) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for p in sorted(d.glob("*.jsonl")):
        out += [json.loads(l) for l in p.read_text().splitlines() if l.strip()]
    return out


def append(path: Path, rows: list[dict[str, Any]]) -> None:
    if not rows:
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a") as f:
        for r in rows:
            f.write(json.dumps(r, separators=(",", ":")) + "\n")


def context(bars: dict[int, float], origin: int) -> list[dict[str, Any]]:
    """The CONTEXT_BARS contiguous closes ending exactly at the origin, or fewer
    if a gap occurs earlier (the worker contract requires at least 256)."""
    out = []
    t = origin
    while t in bars and len(out) < CONTEXT_BARS:
        out.append({"close_time_ms": t, "close": bars[t]})
        t -= INTERVAL_MS
    return out[::-1]


def plan(root: Path, asset: str) -> tuple[int, dict[str, dict[str, Any]], set[tuple[str, str]]] | None:
    """Latest baseline origin with at least one missing independent challenger.

    Returns (origin, baseline_by_horizon, existing_component_pairs). C1/C2
    completion is tracked per horizon; experimental C3 never blocks either.
    """
    fc = read_jsonl(root / "forecasts" / asset)
    if not fc:
        return None
    origin = max(f["origin_ms"] for f in fc)
    at_origin = [f for f in fc if f["origin_ms"] == origin]
    base = {f["horizon"]: f for f in at_origin if f["model"] == "B0-always-neutral"}
    if not base:
        return None
    required = {
        (horizon, model)
        for horizon in base
        for model in (MODELS["chronos"], MODELS["timesfm"])
    }
    existing = {
        (f["horizon"], f["model"])
        for f in at_origin
        if f.get("model") in (MODELS["chronos"], MODELS["timesfm"])
    }
    return (origin, base, existing) if required - existing else None


def records(origin: int, base: dict[str, dict[str, Any]], result: dict[str, Any],
            asset: str, now_iso: str, existing: set[tuple[str, str]] | None = None) -> list[dict[str, Any]]:
    rows = []
    existing = existing or set()
    for o in result["outputs"]:
        b = base.get(o["horizon"])
        if b is None:
            continue
        qc, qt = o.get("chronos_log_return_quantiles"), o.get("timesfm_log_return_quantiles")
        made = []
        if qc is not None:
            made.append(("chronos", class_probs(qc, b["band"]), {"quantiles": qc}))
        if qt is not None:
            made.append(("timesfm", class_probs(qt, b["band"]), {"quantiles": qt}))
        if (
            qc is not None
            and qt is not None
            and (o["horizon"], MODELS["combined"]) not in existing
            and (
                (o["horizon"], MODELS["chronos"]) not in existing
                or (o["horizon"], MODELS["timesfm"]) not in existing
            )
        ):
            combined = [(x + y) / 2 for x, y in zip(
                class_probs(qc, b["band"]), class_probs(qt, b["band"])
            )]
            made.append(("combined", combined, {"experimental": True}))
        for key, probs, extra in made:
            model_id = MODELS[key]
            if (o["horizon"], model_id) in existing:
                continue
            rows.append({
                "origin_ms": origin, "origin_utc": iso(origin), "data_cutoff_utc": iso(origin),
                "created_at": now_iso, "asset": asset, "source": SOURCE,
                "horizon": o["horizon"], "n_bars": b["n_bars"], "target_utc": b["target_utc"],
                "model": model_id, "classes": CLASSES, "probs": probs,
                "k": b["k"], "sigma": b["sigma"], "band": b["band"], "n_train": b["n_train"],
                "protocol": PROTOCOL, "quantile_levels": LEVELS,
                "model_versions": result["model_versions"], **extra,
            })
    return rows


def main(argv: list[str]) -> int:
    root = Path(argv[1])
    asset = argv[2] if len(argv) > 2 else "BTC"
    now = int(time.time() * 1000)
    month = iso(now)[:7]
    p = plan(root, asset)
    if p is None:
        print(f"{asset}: nothing to do (no new baseline origin)")
        return 0
    origin, base, existing = p
    if now - origin > 45 * 60_000:
        print(f"{asset}: origin {iso(origin)} is older than 45 min; skipped")
        return 0
    ctx = context(read_bars(root, asset), origin)
    events_path = root / "events" / f"{month}.jsonl"

    def no_prediction(models: list[str], reason: str) -> dict[str, Any]:
        return {"at": iso(now), "type": "no_prediction", "asset": asset, "origin": iso(origin),
                "models": models, "reason": reason}

    try:
        from models.worker.worker import ModelRuntime
        runtime = ModelRuntime()
        result = runtime.forecast({
            "schema_version": 1, "request_id": f"{asset}-{origin}",
            "forecast_origin_ms": origin, "information_cutoff_ms": origin,
            "horizons": ["1h", "4h", "24h"],
            "assets": [{"symbol": asset, "candles": ctx}],
        })
    except Exception as exc:  # runtime or input failure: nothing to write
        append(events_path, [no_prediction(list(MODELS.values()), f"{type(exc).__name__}: {exc}")])
        print(f"{asset}: NO_PREDICTION {type(exc).__name__}: {exc}")
        return 0
    append(events_path, failure_events(result, no_prediction))
    rows = records(origin, base, result, asset, iso(now), existing)
    append(root / "forecasts" / asset / f"{iso(origin)[:7]}.jsonl", rows)
    d = result["diagnostics"]
    print(f"{asset}: origin={iso(origin)} status={result['status']} challenger_forecasts={len(rows)} "
          f"context_bars={len(ctx)} load_s={d.get('load_s')} inference_ms={d.get('component_inference_ms')} "
          f"errors={result.get('component_errors') or {}}")
    return 0


def failure_events(result: dict[str, Any], make) -> list[dict[str, Any]]:
    """One no_prediction event per failed component; C3 is named with it."""
    out = []
    for component, reason in sorted((result.get("component_errors") or {}).items()):
        out.append(make([MODELS[component], MODELS["combined"]], reason))
    return out


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
