"""Leakage-safe walk-forward evaluation primitives for WP04.

This module is deliberately offline and read-only. It consumes copied ledger
records; it never writes forecasts, outcomes, or production ledger files.

The fold protocol is fixed before scoring:
- rolling training window, chronological test window;
- training outcomes must be resolved by the training cutoff;
- a 24-hour embargo protects the longest (24h) label from crossing a fold;
- horizon-specific k is fitted only on eligible training outcomes;
- the fold's k is frozen for every validation/test label in that fold.

ETF-informed E1 remains an approved prediction model and is included in model
comparisons. The B0-B2 statistical baselines remain market-only references.
"""
from __future__ import annotations

import math
import random
from collections import defaultdict
from datetime import datetime
from typing import Any, Iterable, Sequence

CLASSES = ("UP", "DOWN", "NEUTRAL")
DAY_MS = 86_400_000
HORIZON_BARS = {"1h": 4, "4h": 16, "24h": 96}
HORIZON_MS = {key: bars * 15 * 60_000 for key, bars in HORIZON_BARS.items()}
PROTOCOL = "wp04-walk-forward-v1"
DEFAULT_TRAIN_DAYS = 30
DEFAULT_TEST_DAYS = 7
DEFAULT_STEP_DAYS = 7
DEFAULT_EMBARGO_MS = DAY_MS


def percentile(values: Sequence[float], q: float) -> float:
    """Linear-interpolation percentile, with strict finite/range checks."""
    if not values:
        raise ValueError("percentile requires at least one value")
    if not 0.0 <= q <= 1.0:
        raise ValueError("q must be between 0 and 1")
    ordered = sorted(float(value) for value in values)
    if any(not math.isfinite(value) for value in ordered):
        raise ValueError("percentile values must be finite")
    position = q * (len(ordered) - 1)
    low, high = math.floor(position), math.ceil(position)
    return ordered[low] + (ordered[high] - ordered[low]) * (position - low)


def build_folds(
    first_origin_ms: int,
    last_origin_ms: int,
    *,
    train_days: int = DEFAULT_TRAIN_DAYS,
    test_days: int = DEFAULT_TEST_DAYS,
    step_days: int = DEFAULT_STEP_DAYS,
    embargo_ms: int = DEFAULT_EMBARGO_MS,
) -> list[dict[str, int | str]]:
    """Build rolling, chronological folds with an explicit 24h embargo."""
    if last_origin_ms <= first_origin_ms:
        raise ValueError("last_origin_ms must be after first_origin_ms")
    if min(train_days, test_days, step_days) <= 0 or embargo_ms < 0:
        raise ValueError("window lengths must be positive and embargo non-negative")
    train_ms, test_ms, step_ms = train_days * DAY_MS, test_days * DAY_MS, step_days * DAY_MS
    first_test = first_origin_ms + train_ms + embargo_ms
    folds: list[dict[str, int | str]] = []
    test_start = first_test
    index = 0
    while test_start <= last_origin_ms:
        test_end = min(test_start + test_ms, last_origin_ms + 1)
        folds.append({
            "fold_id": f"wf-{index:03d}",
            "train_start_ms": test_start - embargo_ms - train_ms,
            "train_cutoff_ms": test_start - embargo_ms,
            "test_start_ms": test_start,
            "test_end_ms": test_end,
            "embargo_ms": embargo_ms,
        })
        index += 1
        test_start += step_ms
    return folds


def _number(row: dict[str, Any], key: str) -> float | None:
    value = row.get(key)
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    value = float(value)
    return value if math.isfinite(value) else None


def _parse_iso_ms(value: Any) -> int | None:
    """Parse an ISO-8601 timestamp, including the legacy UTC string fields."""
    if not isinstance(value, str):
        return None
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    if parsed.tzinfo is None:
        return None
    return int(parsed.timestamp() * 1000)


def _timestamp_ms(row: dict[str, Any], ms_key: str, iso_key: str,
                  fallback_iso_keys: tuple[str, ...] = ()) -> int | None:
    value = row.get(ms_key)
    if isinstance(value, int) and not isinstance(value, bool):
        return value
    for key in (iso_key, *fallback_iso_keys):
        parsed = _parse_iso_ms(row.get(key))
        if parsed is not None:
            return parsed
    return None


def _origin(row: dict[str, Any]) -> int | None:
    value = row.get("origin_ms")
    return value if isinstance(value, int) and not isinstance(value, bool) else None


def _target(row: dict[str, Any], horizon: str) -> int | None:
    value = _timestamp_ms(row, "target_ms", "target_utc")
    if value is not None:
        return value
    origin = _origin(row)
    bars = row.get("n_bars", HORIZON_BARS.get(horizon))
    if origin is None or not isinstance(bars, int):
        return None
    return origin + bars * 15 * 60_000


def join_forecasts_outcomes(
    forecasts: Iterable[dict[str, Any]],
    outcomes: Iterable[dict[str, Any]],
) -> list[dict[str, Any]]:
    """Join latest immutable forecast revisions to their latest outcomes.

    Forecast revisions are reduced by (origin, horizon, model) using
    created_at_ms. Outcomes are joined by forecast_record_id; legacy rows
    without a forecast ID use the exact legacy key. An outcome belonging to
    an older forecast revision is never attached to the latest forecast.
    """
    forecast_list = list(forecasts)
    latest_forecasts: dict[tuple[int, Any, Any], dict[str, Any]] = {}
    for row in forecast_list:
        origin = _origin(row)
        if origin is None:
            continue
        key = (origin, row.get("horizon"), row.get("model"))
        stamp = _timestamp_ms(row, "created_at_ms", "created_at") or 0
        previous = latest_forecasts.get(key)
        previous_stamp = previous.get("created_at_ms", 0) if previous else -1
        if previous is None or stamp >= previous_stamp:
            latest_forecasts[key] = row

    by_id = {row.get("record_id"): row for row in latest_forecasts.values() if row.get("record_id")}
    by_key = {
        (_origin(row), row.get("horizon"), row.get("model")): row
        for row in latest_forecasts.values()
        if _origin(row) is not None
    }
    latest_outcomes: dict[str, dict[str, Any]] = {}
    for outcome in outcomes:
        identity = outcome.get("forecast_record_id")
        if not identity:
            identity = f"legacy:{outcome.get('origin_ms')}:{outcome.get('horizon')}:{outcome.get('model')}"
        key = str(identity)
        # The pre-v1 ledger has no created_at field; its resolved_at is the
        # recorded availability time for that legacy outcome.
        stamp = _timestamp_ms(outcome, "created_at_ms", "created_at", ("resolved_at",)) or 0
        previous = latest_outcomes.get(key)
        previous_stamp = previous.get("created_at_ms", 0) if previous else -1
        if previous is None or stamp >= previous_stamp:
            latest_outcomes[key] = outcome

    joined = []
    for identity, outcome in latest_outcomes.items():
        forecast_id = outcome.get("forecast_record_id")
        if forecast_id:
            forecast = by_id.get(forecast_id)
            if forecast is None and str(forecast_id).startswith("legacy:"):
                forecast = by_key.get((_origin(outcome), outcome.get("horizon"), outcome.get("model")))
            if forecast is None:
                continue
        else:
            forecast = by_key.get((_origin(outcome), outcome.get("horizon"), outcome.get("model")))
            if forecast is None:
                continue
        joined.append({**forecast, **outcome, "model": forecast.get("model")})
    return sorted(joined, key=lambda row: (_origin(row) or 0, str(row.get("horizon", "")),
                                           str(row.get("model", ""))))


def resolved_training_samples(
    rows: Iterable[dict[str, Any]],
    horizon: str,
    fold: dict[str, Any],
) -> list[dict[str, Any]]:
    """Return one valid resolved sample per origin, strictly before cutoff.

    Multiple model forecasts share the same outcome. B0 is preferred as the
    reference record; otherwise the first valid record is retained. An
    outcome resolved after the fold cutoff is never eligible for k fitting.
    """
    if horizon not in HORIZON_BARS:
        raise ValueError(f"unsupported horizon: {horizon}")
    start, cutoff = int(fold["train_start_ms"]), int(fold["train_cutoff_ms"])
    by_origin: dict[int, dict[str, Any]] = {}
    for row in rows:
        if row.get("horizon") != horizon or row.get("status") != "RESOLVED":
            continue
        origin = _origin(row)
        target = _target(row, horizon)
        realized = _number(row, "log_return")
        sigma = _number(row, "sigma")
        bars = row.get("n_bars", HORIZON_BARS[horizon])
        resolved_at = _timestamp_ms(row, "resolved_at_ms", "resolved_at")
        # Legacy outcomes predate created_at_ms/created_at. Their resolved_at
        # is the only recorded availability timestamp, so use it conservatively.
        created_at = _timestamp_ms(row, "created_at_ms", "created_at", ("resolved_at",))
        if origin is None or target is None or realized is None or sigma is None:
            continue
        if not isinstance(bars, int) or bars <= 0 or sigma <= 0:
            continue
        # resolved_at_ms is the target-close event time; created_at_ms is
        # when the outcome record became available to the evaluator.
        if (not isinstance(resolved_at, int) or resolved_at < target
                or not isinstance(created_at, int) or created_at > cutoff):
            continue
        if origin < start or origin >= cutoff or target > cutoff:
            continue
        previous = by_origin.get(origin)
        if previous is None or row.get("model") == "B0-always-neutral":
            by_origin[origin] = {**row, "sigma": sigma, "log_return": realized, "n_bars": bars}
    return [by_origin[key] for key in sorted(by_origin)]


def fit_neutral_band_k(training_rows: Sequence[dict[str, Any]], horizon: str) -> float:
    """Fit the approved 33.3rd percentile using training rows only."""
    if horizon not in HORIZON_BARS:
        raise ValueError(f"unsupported horizon: {horizon}")
    values = []
    expected_bars = HORIZON_BARS[horizon]
    for row in training_rows:
        realized = _number(row, "log_return")
        sigma = _number(row, "sigma")
        bars = row.get("n_bars", expected_bars)
        if realized is None or sigma is None or sigma <= 0 or bars != expected_bars:
            continue
        values.append(abs(realized) / (sigma * math.sqrt(expected_bars)))
    if not values:
        raise ValueError(f"no eligible training outcomes for {horizon}")
    return percentile(values, 1.0 / 3.0)


def label_return(log_return: float, sigma: float, k: float, n_bars: int) -> str:
    """Apply a frozen fold-specific volatility-adjusted neutral band."""
    values = (log_return, sigma, k)
    if any(not math.isfinite(float(value)) for value in values):
        raise ValueError("label inputs must be finite")
    if sigma <= 0 or k < 0 or n_bars <= 0:
        raise ValueError("sigma and n_bars must be positive; k cannot be negative")
    band = k * sigma * math.sqrt(n_bars)
    if log_return > band:
        return "UP"
    if log_return < -band:
        return "DOWN"
    return "NEUTRAL"


def class_prior(training_rows: Sequence[dict[str, Any]], horizon: str, k: float,
                epsilon: float = 1.0) -> list[float]:
    """Laplace-smoothed class prior from labels made with this fold's k."""
    if epsilon <= 0 or not math.isfinite(epsilon):
        raise ValueError("epsilon must be finite and positive")
    counts = {name: epsilon for name in CLASSES}
    bars = HORIZON_BARS[horizon]
    for row in training_rows:
        realized, sigma = _number(row, "log_return"), _number(row, "sigma")
        if realized is None or sigma is None or sigma <= 0:
            continue
        counts[label_return(realized, sigma, k, bars)] += 1.0
    total = sum(counts.values())
    return [counts[name] / total for name in CLASSES]


def _prediction_metrics(rows: Sequence[dict[str, Any]]) -> dict[str, Any]:
    matrix = [[0 for _ in CLASSES] for _ in CLASSES]
    brier_total = log_total = correct = 0.0
    calibration_bins: list[list[tuple[float, float]]] = [[] for _ in range(10)]
    n = 0
    for row in rows:
        truth = row.get("label")
        probs = row.get("probs")
        if truth not in CLASSES or not isinstance(probs, (list, tuple)) or len(probs) != 3:
            continue
        try:
            p = [float(value) for value in probs]
        except (TypeError, ValueError):
            continue
        if any(not math.isfinite(value) or value < 0 or value > 1 for value in p):
            continue
        total = sum(p)
        if total <= 0 or abs(total - 1.0) > 1e-5:
            continue
        actual = CLASSES.index(truth)
        predicted = max(range(3), key=lambda index: (p[index], -index))
        matrix[actual][predicted] += 1
        correct += float(actual == predicted)
        brier_total += sum((p[i] - float(i == actual)) ** 2 for i in range(3))
        log_total += -math.log(max(p[actual], 1e-15))
        confidence = p[predicted]
        calibration_bins[min(int(confidence * 10), 9)].append(
            (confidence, float(predicted == actual))
        )
        n += 1
    if n == 0:
        return {"n": 0}
    support = [sum(matrix[i]) for i in range(3)]
    predicted_support = [sum(matrix[i][j] for i in range(3)) for j in range(3)]
    recalls = [matrix[i][i] / support[i] for i in range(3) if support[i]]
    precisions = {
        CLASSES[j]: (matrix[j][j] / predicted_support[j] if predicted_support[j] else None)
        for j in range(3)
    }
    class_recalls = {
        CLASSES[i]: (matrix[i][i] / support[i] if support[i] else None)
        for i in range(3)
    }
    total_correct = sum(matrix[i][i] for i in range(3))
    calibration_error = sum(
        len(bucket) / n * abs(
            sum(item[0] for item in bucket) / len(bucket)
            - sum(item[1] for item in bucket) / len(bucket)
        )
        for bucket in calibration_bins if bucket
    )
    sum_pred_sq = sum(value * value for value in predicted_support)
    sum_true_sq = sum(value * value for value in support)
    denominator = math.sqrt(max(0.0, (n * n - sum_pred_sq) * (n * n - sum_true_sq)))
    mcc = ((total_correct * n - sum(support[i] * predicted_support[i] for i in range(3))) /
           denominator) if denominator else None
    return {
        "n": n,
        "accuracy": correct / n,
        "balanced_accuracy": sum(recalls) / len(recalls),
        "mcc": mcc,
        "brier": brier_total / n,
        "log_loss": log_total / n,
        "calibration_error": calibration_error,
        "precision": precisions,
        "recall": class_recalls,
        "confusion_matrix": matrix,
    }


def evaluate_predictions(rows: Sequence[dict[str, Any]]) -> dict[str, Any]:
    """Score validated UP/DOWN/NEUTRAL probability rows."""
    return _prediction_metrics(rows)


def block_bootstrap_interval(
    rows: Sequence[dict[str, Any]],
    metric: str,
    *,
    samples: int = 500,
    seed: int = 20261219,
) -> dict[str, float | int | None]:
    """Deterministic day-block bootstrap interval for a scalar metric.

    Resampling whole UTC days preserves within-day dependence better than
    independent row resampling. The interval is descriptive, not a claim that
    adjacent days are independent.
    """
    if samples < 1:
        raise ValueError("samples must be positive")
    grouped: dict[int, list[dict[str, Any]]] = defaultdict(list)
    for row in rows:
        origin = _origin(row)
        if origin is not None:
            grouped[origin // DAY_MS].append(row)
    days = sorted(grouped)
    if len(days) < 2:
        return {"n_days": len(days), "samples": 0, "lower_95": None, "upper_95": None}
    rng = random.Random(seed)
    values = []
    for _ in range(samples):
        picked = [rng.choice(days) for _ in days]
        sample_rows = [row for day in picked for row in grouped[day]]
        result = _prediction_metrics(sample_rows)
        value = result.get(metric)
        if isinstance(value, (int, float)) and math.isfinite(value):
            values.append(float(value))
    if not values:
        return {"n_days": len(days), "samples": 0, "lower_95": None, "upper_95": None}
    return {
        "n_days": len(days),
        "samples": len(values),
        "lower_95": percentile(values, 0.025),
        "upper_95": percentile(values, 0.975),
    }


def fold_test_rows(
    rows: Iterable[dict[str, Any]],
    horizon: str,
    fold: dict[str, Any],
    k: float,
) -> list[dict[str, Any]]:
    """Re-label resolved test outcomes with the fold's frozen k."""
    if horizon not in HORIZON_BARS:
        raise ValueError(f"unsupported horizon: {horizon}")
    start, end = int(fold["test_start_ms"]), int(fold["test_end_ms"])
    out = []
    for row in rows:
        if row.get("horizon") != horizon or row.get("status") != "RESOLVED":
            continue
        origin = _origin(row)
        realized, sigma = _number(row, "log_return"), _number(row, "sigma")
        if origin is None or not start <= origin < end or realized is None or sigma is None or sigma <= 0:
            continue
        target = _target(row, horizon)
        resolved_at = _timestamp_ms(row, "resolved_at_ms", "resolved_at")
        created_at = _timestamp_ms(row, "created_at_ms", "created_at", ("resolved_at",))
        if (target is None or not isinstance(resolved_at, int) or resolved_at < target
                or not isinstance(created_at, int) or created_at < resolved_at):
            continue
        copy = dict(row)
        copy["label"] = label_return(realized, sigma, k, HORIZON_BARS[horizon])
        out.append(copy)
    return sorted(out, key=lambda row: (_origin(row) or 0, str(row.get("model", ""))))
