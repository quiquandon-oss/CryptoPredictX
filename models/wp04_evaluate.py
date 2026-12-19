"""Offline WP04 walk-forward evaluation over a copied CryptoPredict X ledger.

Usage:
    python -m models.wp04_evaluate <copied-ledger-root> [asset]

The command is read-only. It does not connect to GitHub, fetch private ETF
records, write ledger files, or run production models.
"""
from __future__ import annotations

import csv
import hashlib
import json
import math
import subprocess
import sys
from collections import defaultdict
from pathlib import Path
from typing import Any

from models.walk_forward import (
    CLASSES,
    DAY_MS,
    HORIZON_BARS,
    block_bootstrap_interval,
    build_folds,
    class_prior,
    evaluate_predictions,
    fit_neutral_band_k,
    fold_test_rows,
    join_forecasts_outcomes,
    label_return,
    resolved_training_samples,
)

INTERVAL_MS = 15 * 60_000
EPS = 0.01
QUANTILE_LEVELS = [0.1, 0.2, 0.3, 0.4, 0.5, 0.6, 0.7, 0.8, 0.9]
MODEL_B0 = "B0-always-neutral"
MODEL_B1 = "B1-class-prior"
MODEL_B2 = "B2-persistence"
MODEL_C1 = "C1-chronos3-tiny"
MODEL_C2 = "C2-timesfm2.5"
MODEL_E1 = "E1-etf-flow"
MODEL_LR = "LR-logistic"
MODEL_SET = (MODEL_B0, MODEL_B1, MODEL_B2, MODEL_C1, MODEL_C2, MODEL_E1, MODEL_LR)
MIN_TRAINING_SAMPLES = 200
TECHNICAL_FEATURES = (
    "ret_15m", "ret_1h", "ret_4h", "ret_24h",
    "realized_vol_1h", "realized_vol_4h", "realized_vol_24h", "atr_14_pct",
    "ema_12_gap", "ema_26_gap", "ema_12_26_gap", "sma_20_gap", "sma_50_gap",
    "sma_200_gap", "macd_pct", "macd_signal_pct", "macd_histogram_pct",
    "range_24h_pct", "breakout_high_24h_pct", "breakout_low_24h_pct",
    "drawdown_24h_pct", "drawdown_7d_pct", "volume_ratio_20",
    "volume_change_1h", "volume_zscore_24h", "relative_strength_btc_1h",
    "relative_strength_btc_4h", "relative_strength_btc_24h",
    "cross_asset_correlation_24h", "market_breadth_24h",
)
ETF_FEATURES = ("flow_1d_usd_m", "flow_3d_usd_m", "flow_5d_usd_m", "last_flow_age_days")
FEATURE_NAMES = TECHNICAL_FEATURES + ETF_FEATURES


def read_jsonl_dir(path: Path) -> list[dict[str, Any]]:
    rows = []
    if not path.exists():
        return rows
    for file in sorted(path.glob("*.jsonl")):
        with file.open(encoding="utf-8") as handle:
            for line_number, line in enumerate(handle, 1):
                if not line.strip():
                    continue
                try:
                    value = json.loads(line)
                except json.JSONDecodeError as exc:
                    raise ValueError(f"{file}:{line_number}: invalid JSON: {exc}") from exc
                if not isinstance(value, dict):
                    raise ValueError(f"{file}:{line_number}: ledger row is not an object")
                rows.append(value)
    return rows


def read_market_closes(root: Path, asset: str) -> dict[int, float]:
    """Return close prices keyed by candle END time from copied market CSVs."""
    directory = root / "candles" / "hyperliquid-perp" / asset / "15m"
    closes: dict[int, float] = {}
    if not directory.exists():
        return closes
    for file in sorted(directory.glob("*.csv")):
        with file.open(newline="", encoding="utf-8") as handle:
            for row in csv.DictReader(handle):
                end = int(row["open_time_ms"]) + INTERVAL_MS
                close = float(row["close"])
                if not math.isfinite(close) or close <= 0:
                    raise ValueError(f"{file}: invalid close at {end}")
                if end in closes and closes[end] != close:
                    raise ValueError(f"duplicate candle end with conflicting close: {end}")
                closes[end] = close
    return closes


def _parse_iso_ms(value: Any) -> int | None:
    if not isinstance(value, str):
        return None
    from datetime import datetime
    try:
        return int(datetime.fromisoformat(value.replace("Z", "+00:00")).timestamp() * 1000)
    except ValueError:
        return None


def _created_ms(row: dict[str, Any]) -> int:
    stamp = row.get("created_at_ms")
    if isinstance(stamp, int):
        return stamp
    return _parse_iso_ms(row.get("created_at")) or 0


def load_feature_maps(root: Path, asset: str) -> tuple[dict[int, list[dict[str, Any]]], dict[int, list[dict[str, Any]]]]:
    technical: dict[int, list[dict[str, Any]]] = defaultdict(list)
    for row in read_jsonl_dir(root / "features" / asset):
        origin = row.get("origin_ms")
        if isinstance(origin, int):
            technical[origin].append(row)
    etf: dict[int, list[dict[str, Any]]] = defaultdict(list)
    for row in read_jsonl_dir(root / "features" / "etf" / asset):
        origin = row.get("origin_ms")
        if isinstance(origin, int):
            etf[origin].append(row)
    for rows in technical.values():
        rows.sort(key=_created_ms)
    for rows in etf.values():
        rows.sort(key=_created_ms)
    return dict(technical), dict(etf)


def _feature_row(rows: list[dict[str, Any]] | None, origin: int,
                 asof_ms: int | None, *, technical: bool) -> dict[str, Any] | None:
    eligible = []
    origin_utc = _iso_from_ms(origin)
    for row in rows or []:
        created = _created_ms(row)
        if asof_ms is not None and created > asof_ms:
            continue
        if technical:
            cutoff = row.get("information_cutoff_ms")
            if asof_ms is not None and isinstance(cutoff, int) and cutoff > asof_ms:
                continue
        else:
            first_seen = row.get("snapshot_first_seen_utc")
            if not isinstance(first_seen, str) or first_seen > origin_utc:
                continue
        eligible.append(row)
    return max(eligible, key=_created_ms) if eligible else None


def feature_values(origin: int, technical: dict[int, list[dict[str, Any]]],
                   etf: dict[int, list[dict[str, Any]]],
                   asof_ms: int | None = None) -> dict[str, float | None]:
    values: dict[str, float | None] = {name: None for name in FEATURE_NAMES}
    snapshot = _feature_row(technical.get(origin), origin, asof_ms, technical=True)
    if snapshot and snapshot.get("quality_status") == "ACCEPTED":
        features = snapshot.get("features")
        if isinstance(features, dict):
            for name in TECHNICAL_FEATURES:
                value = features.get(name)
                if isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value):
                    values[name] = float(value)
    flow = _feature_row(etf.get(origin), origin, asof_ms, technical=False)
    if flow and flow.get("status") == "OK":
        for name in ETF_FEATURES:
            value = flow.get(name)
            if isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value):
                values[name] = float(value)
    return values


def _iso_from_ms(value: int) -> str:
    from datetime import datetime, timezone
    return datetime.fromtimestamp(value / 1000, tz=timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def regime_labels(origin: int, technical: dict[int, list[dict[str, Any]]],
                  asof_ms: int | None = None) -> tuple[str, str, str]:
    snapshot = _feature_row(technical.get(origin), origin, asof_ms, technical=True)
    if not snapshot or snapshot.get("quality_status") != "ACCEPTED":
        return "UNKNOWN", "UNKNOWN", "UNKNOWN"
    trend = snapshot.get("trend_probabilities")
    volatility = snapshot.get("volatility_probabilities")
    trend_names = ("BULLISH", "BEARISH", "SIDEWAYS")
    volatility_names = ("HIGH_VOLATILITY", "LOW_VOLATILITY")
    trend_label = "UNKNOWN"
    volatility_label = "UNKNOWN"
    if isinstance(trend, (list, tuple)) and len(trend) == 3:
        try:
            values = [float(value) for value in trend]
            if all(math.isfinite(value) for value in values):
                trend_label = trend_names[max(range(3), key=lambda index: values[index])]
        except (TypeError, ValueError):
            pass
    if isinstance(volatility, (list, tuple)) and len(volatility) == 2:
        try:
            values = [float(value) for value in volatility]
            if all(math.isfinite(value) for value in values):
                volatility_label = volatility_names[max(range(2), key=lambda index: values[index])]
        except (TypeError, ValueError):
            pass
    return trend_label, volatility_label, str(snapshot.get("regime_calibration_status", "UNKNOWN"))


def _median(values: list[float]) -> float:
    ordered = sorted(values)
    middle = len(ordered) // 2
    if len(ordered) % 2:
        return ordered[middle]
    return (ordered[middle - 1] + ordered[middle]) / 2.0


def fit_feature_scaler(rows: list[dict[str, float | None]]) -> dict[str, tuple[float, float]]:
    """Fit median imputation and standardisation on training rows only."""
    scaler = {}
    for name in FEATURE_NAMES:
        present = [float(row[name]) for row in rows
                   if isinstance(row.get(name), (int, float)) and math.isfinite(float(row[name]))]
        if not present:
            continue
        mean = sum(present) / len(present)
        variance = sum((value - mean) ** 2 for value in present) / max(1, len(present) - 1)
        scale = math.sqrt(variance) if variance > 1e-12 else 1.0
        scaler[name] = (_median(present), scale)
    return scaler


def transform_features(row: dict[str, float | None],
                       scaler: dict[str, tuple[float, float]]) -> list[float]:
    out = []
    for name, (median, scale) in scaler.items():
        value = row.get(name)
        missing = not isinstance(value, (int, float)) or not math.isfinite(float(value))
        imputed = median if missing else float(value)
        out.append(max(-10.0, min(10.0, (imputed - median) / scale)))
        out.append(1.0 if missing else 0.0)
    return out


def _softmax(logits: list[float]) -> list[float]:
    maximum = max(logits)
    exps = [math.exp(max(-60.0, min(60.0, value - maximum))) for value in logits]
    total = sum(exps)
    return [value / total for value in exps]


def fit_logistic_regression(
    vectors: list[list[float]],
    labels: list[str],
    *,
    learning_rate: float = 0.1,
    epochs: int = 200,
    l2: float = 0.01,
    min_samples: int = 200,
) -> list[list[float]] | None:
    """Deterministic full-batch multinomial logistic regression."""
    if len(vectors) != len(labels) or len(vectors) < min_samples or not vectors:
        return None
    if len({len(vector) for vector in vectors}) != 1 or len(set(labels)) < 2:
        return None
    dimension = len(vectors[0]) + 1
    weights = [[0.0] * dimension for _ in CLASSES]
    y = [CLASSES.index(label) for label in labels]
    count = float(len(vectors))
    for _ in range(epochs):
        gradients = [[0.0] * dimension for _ in CLASSES]
        for vector, actual in zip(vectors, y):
            x = [1.0, *vector]
            probs = _softmax([sum(w * value for w, value in zip(row, x)) for row in weights])
            for class_index in range(3):
                error = probs[class_index] - float(class_index == actual)
                for j, value in enumerate(x):
                    gradients[class_index][j] += error * value
        for class_index in range(3):
            for j in range(dimension):
                penalty = 0.0 if j == 0 else l2 * weights[class_index][j]
                weights[class_index][j] -= learning_rate * (gradients[class_index][j] / count + penalty)
    return weights


def predict_logistic(weights: list[list[float]], vector: list[float]) -> list[float]:
    x = [1.0, *vector]
    return _softmax([sum(w * value for w, value in zip(row, x)) for row in weights])


def _quantile_probabilities(quantiles: Any, band: float) -> list[float] | None:
    if not isinstance(quantiles, list) or len(quantiles) != 9:
        return None
    try:
        q = [float(value) for value in quantiles]
    except (TypeError, ValueError):
        return None
    if any(not math.isfinite(value) for value in q) or any(b < a for a, b in zip(q, q[1:])):
        return None

    def cdf(x: float) -> float:
        points = list(zip(q, QUANTILE_LEVELS))
        exact = [level for value, level in points if value == x]
        if exact:
            return max(exact)
        if x <= points[0][0]:
            (x0, p0), (x1, p1) = points[0], points[1]
        elif x >= points[-1][0]:
            (x0, p0), (x1, p1) = points[-2], points[-1]
        else:
            for (x0, p0), (x1, p1) in zip(points, points[1:]):
                if x0 <= x <= x1:
                    break
        if x1 == x0:
            return min(1.0, max(0.0, p1 if x >= x1 else p0))
        return min(1.0, max(0.0, p0 + (p1 - p0) * (x - x0) / (x1 - x0)))

    down = cdf(-band)
    up = 1.0 - cdf(band)
    raw = [up, down, max(0.0, 1.0 - up - down)]
    total = sum(raw)
    if total <= 0:
        return None
    return [(1.0 - 3 * EPS) * (value / total) + EPS for value in raw]


def _one_hot(label: str) -> list[float]:
    return [1.0 - 2 * EPS if name == label else EPS for name in CLASSES]


def _tilt_e1(base: list[float], feature: dict[str, Any], forecast: dict[str, Any]) -> list[float] | None:
    if feature.get("status") != "OK" or feature.get("last_flow_age_days") is None:
        return None
    if feature["last_flow_age_days"] > 4:
        return None
    flow = feature.get("flow_3d_usd_m")
    if not isinstance(flow, (int, float)) or not math.isfinite(float(flow)):
        return None
    params = forecast.get("model_params") if isinstance(forecast.get("model_params"), dict) else {}
    tilt_max = float(params.get("tilt_max", 0.10))
    flow_scale = float(params.get("flow_scale_usd_m", 1000.0))
    if not math.isfinite(tilt_max) or not math.isfinite(flow_scale) or flow_scale <= 0:
        return None
    up, down, neutral = base
    tilt = tilt_max * math.tanh(float(flow) / flow_scale)
    if tilt > 0:
        moved = min(tilt, max(down - EPS, 0.0))
        up, down = up + moved, down - moved
    elif tilt < 0:
        moved = min(-tilt, max(up - EPS, 0.0))
        up, down = up - moved, down + moved
    return [round(up, 6), round(down, 6), round(neutral, 6)]


def _e1_consistency_delta(b1_forecast: dict[str, Any] | None,
                          e1_forecast: dict[str, Any],
                          feature: dict[str, Any]) -> float | None:
    """Compare stored E1 probabilities with the same-origin stored B1 base."""
    if b1_forecast is None:
        return None
    base_raw, stored_raw = b1_forecast.get("probs"), e1_forecast.get("probs")
    if (not isinstance(base_raw, list) or len(base_raw) != 3
            or not isinstance(stored_raw, list) or len(stored_raw) != 3):
        return None
    try:
        base = [float(value) for value in base_raw]
        stored = [float(value) for value in stored_raw]
    except (TypeError, ValueError):
        return None
    if (not all(math.isfinite(value) and 0.0 <= value <= 1.0 for value in base + stored)
            or abs(sum(base) - 1.0) > 1e-5 or abs(sum(stored) - 1.0) > 1e-5):
        return None
    recomputed = _tilt_e1(base, feature, e1_forecast)
    if recomputed is None:
        return None
    return max(abs(actual - expected) for actual, expected in zip(recomputed, stored))


def _hash_files(paths: list[Path]) -> dict[str, str]:
    result = {}
    for path in sorted(set(paths)):
        if not path.is_file():
            continue
        digest = hashlib.sha256(path.read_bytes()).hexdigest()
        result[str(path)] = digest
    return result


def evaluate_ledger(root: Path, asset: str = "BTC", *, train_days: int = 30,
                    test_days: int = 7, step_days: int = 7) -> dict[str, Any]:
    forecasts = read_jsonl_dir(root / "forecasts" / asset)
    outcomes = read_jsonl_dir(root / "outcomes" / asset)
    if not forecasts or not outcomes:
        return {"status": "INSUFFICIENT_DATA", "reason": "forecast or outcome ledger is empty",
                "asset": asset, "protocol": "wp04-walk-forward-v1"}
    joined = join_forecasts_outcomes(forecasts, outcomes)
    if not joined:
        return {"status": "INSUFFICIENT_DATA", "reason": "no forecast/outcome identity joins",
                "asset": asset, "protocol": "wp04-walk-forward-v1"}
    origins = [_origin for row in joined if isinstance((_origin := row.get("origin_ms")), int)]
    if not origins:
        return {"status": "INSUFFICIENT_DATA", "reason": "no valid forecast origins",
                "asset": asset, "protocol": "wp04-walk-forward-v1"}
    folds = build_folds(min(origins), max(origins), train_days=train_days,
                        test_days=test_days, step_days=step_days, embargo_ms=DAY_MS)
    if not folds:
        return {"status": "INSUFFICIENT_DATA", "reason": "not enough history for first walk-forward fold",
                "asset": asset, "protocol": "wp04-walk-forward-v1",
                "first_origin_ms": min(origins), "last_origin_ms": max(origins)}
    closes = read_market_closes(root, asset)
    technical, etf = load_feature_maps(root, asset)
    asof_by_origin: dict[int, int] = {}
    for forecast in forecasts:
        origin = forecast.get("origin_ms")
        if isinstance(origin, int):
            asof_by_origin[origin] = max(asof_by_origin.get(origin, 0), _created_ms(forecast))
    aggregate: dict[tuple[str, str], list[dict[str, Any]]] = defaultdict(list)
    e1_consistency: dict[str, list[float]] = defaultdict(list)
    fold_summaries = []

    for fold in folds:
        fold_summary: dict[str, Any] = {"fold_id": fold["fold_id"], "test_start_ms": fold["test_start_ms"],
                                        "test_end_ms": fold["test_end_ms"], "horizons": {}}
        for horizon, bars in HORIZON_BARS.items():
            training = resolved_training_samples(joined, horizon, fold)
            if len(training) < MIN_TRAINING_SAMPLES:
                fold_summary["horizons"][horizon] = {
                    "status": "INSUFFICIENT_TRAINING", "n_train": len(training)}
                continue
            try:
                k = fit_neutral_band_k(training, horizon)
            except ValueError as exc:
                fold_summary["horizons"][horizon] = {"status": "NO_K", "reason": str(exc)}
                continue
            prior = class_prior(training, horizon, k)
            test = fold_test_rows(joined, horizon, fold, k)
            if not test:
                fold_summary["horizons"][horizon] = {
                    "status": "NO_RESOLVED_TEST_OUTCOMES", "n_train": len(training), "k_h": k}
                continue
            test_b0 = {}
            stored_b1_by_origin = {}
            for row in test:
                if row.get("model") == MODEL_B0:
                    test_b0[row["origin_ms"]] = row
                elif row.get("model") == MODEL_B1:
                    stored_b1_by_origin[row["origin_ms"]] = row

            model_counts = CounterLike()
            for row in test:
                model = row.get("model")
                if model not in (MODEL_B0, MODEL_B1, MODEL_B2, MODEL_C1, MODEL_C2, MODEL_E1):
                    continue
                origin = row["origin_ms"]
                sigma = float(row["sigma"])
                probs = None
                if model == MODEL_B0:
                    probs = _one_hot("NEUTRAL")
                elif model == MODEL_B1:
                    probs = prior
                elif model == MODEL_B2:
                    current = closes.get(origin)
                    previous = closes.get(origin - bars * INTERVAL_MS)
                    if current and previous and previous > 0:
                        past_return = math.log(current / previous)
                        probs = _one_hot(label_return(past_return, sigma, k, bars))
                elif model in (MODEL_C1, MODEL_C2):
                    band = k * sigma * math.sqrt(bars)
                    probs = _quantile_probabilities(row.get("quantiles"), band)
                elif model == MODEL_E1:
                    feature = _feature_row(etf.get(origin), origin, asof_by_origin.get(origin),
                                           technical=False) or {}
                    probs = _tilt_e1(prior, feature, row)
                    # The consistency check must reproduce the live E1 rule
                    # from the same-origin stored B1 forecast, not the fold's
                    # training-only prior used for evaluation scoring.
                    delta = _e1_consistency_delta(stored_b1_by_origin.get(origin), row, feature)
                    if delta is not None:
                        e1_consistency[horizon].append(delta)
                if probs is not None:
                    trend_regime, volatility_regime, regime_status = regime_labels(
                        origin, technical, asof_by_origin.get(origin))
                    aggregate[(horizon, model)].append({
                        "origin_ms": origin, "label": row["label"], "probs": probs,
                        "trend_regime": trend_regime, "volatility_regime": volatility_regime,
                        "regime_calibration_status": regime_status})
                    model_counts[model] = model_counts.get(model, 0) + 1

            # Logistic regression is trained and transformed independently inside each fold.
            train_vectors_raw = [feature_values(row["origin_ms"], technical, etf,
                                                asof_by_origin.get(row["origin_ms"])) for row in training]
            train_pairs = [
                (vector, label_return(float(row["log_return"]), float(row["sigma"]), k, bars))
                for row, vector in zip(training, train_vectors_raw)
                if any(value is not None for value in vector.values())
            ]
            if train_pairs:
                train_vectors_raw = [pair[0] for pair in train_pairs]
                train_labels = [pair[1] for pair in train_pairs]
                scaler = fit_feature_scaler(train_vectors_raw)
            else:
                scaler = {}
            if scaler and len(train_pairs) >= MIN_TRAINING_SAMPLES:
                train_vectors = [transform_features(row, scaler) for row in train_vectors_raw]
                weights = fit_logistic_regression(train_vectors, train_labels)
                if weights is not None:
                    scored_lr = 0
                    for origin, row in sorted(test_b0.items()):
                        vector_raw = feature_values(origin, technical, etf, asof_by_origin.get(origin))
                        if not any(value is not None for value in vector_raw.values()):
                            continue
                        vector = transform_features(vector_raw, scaler)
                        trend_regime, volatility_regime, regime_status = regime_labels(
                            origin, technical, asof_by_origin.get(origin))
                        aggregate[(horizon, MODEL_LR)].append({
                            "origin_ms": origin, "label": row["label"],
                            "probs": predict_logistic(weights, vector),
                            "trend_regime": trend_regime, "volatility_regime": volatility_regime,
                            "regime_calibration_status": regime_status})
                        scored_lr += 1
                    model_counts[MODEL_LR] = scored_lr

            fold_summary["horizons"][horizon] = {
                "status": "SCORED", "n_train": len(training), "k_h": k,
                "n_test_outcomes": len(test), "model_counts": model_counts,
            }
        fold_summaries.append(fold_summary)

    results = []
    for (horizon, model), rows in sorted(aggregate.items()):
        metrics = evaluate_predictions(rows)
        metrics["balanced_accuracy_ci_95"] = block_bootstrap_interval(rows, "balanced_accuracy")
        metrics["mcc_ci_95"] = block_bootstrap_interval(rows, "mcc")
        results.append({"horizon": horizon, "model": model,
                        "offline_only": model == MODEL_LR, **metrics})

    by_regime = []
    grouped_regimes: dict[tuple[str, str, str, str, str], list[dict[str, Any]]] = defaultdict(list)
    for (horizon, model), rows in aggregate.items():
        for row in rows:
            key = (horizon, model, row["trend_regime"], row["volatility_regime"],
                   row["regime_calibration_status"])
            grouped_regimes[key].append(row)
    for (horizon, model, trend, volatility, calibration_status), rows in sorted(grouped_regimes.items()):
        metrics = evaluate_predictions(rows)
        by_regime.append({
            "horizon": horizon, "model": model, "offline_only": model == MODEL_LR,
            "trend_regime": trend,
            "volatility_regime": volatility, "regime_calibration_status": calibration_status,
            **metrics,
        })

    source_files = list((root / "forecasts" / asset).glob("*.jsonl"))
    source_files += list((root / "outcomes" / asset).glob("*.jsonl"))
    source_files += list((root / "features" / asset).glob("*.jsonl"))
    source_files += list((root / "features" / "etf" / asset).glob("*.jsonl"))
    source_files += list((root / "candles" / "hyperliquid-perp" / asset / "15m").glob("*.csv"))
    config = {
        "protocol": "wp04-walk-forward-v1",
        "asset": asset,
        "horizons": list(HORIZON_BARS),
        "fold_config": {"train_days": train_days, "test_days": test_days,
                        "step_days": step_days, "embargo_ms": DAY_MS},
        "neutral_band_percentile": 1.0 / 3.0,
        "minimum_training_samples": MIN_TRAINING_SAMPLES,
        "logistic_regression": {
            "learning_rate": 0.1, "epochs": 200, "l2": 0.01,
            "minimum_samples": MIN_TRAINING_SAMPLES,
            "features": list(FEATURE_NAMES),
        },
        "class_order": list(CLASSES),
    }
    config_sha256 = hashlib.sha256(
        json.dumps(config, sort_keys=True, separators=(",", ":"), allow_nan=False).encode("utf-8")
    ).hexdigest()
    return {
        "status": "SCORED" if results else "NO_SCORABLE_MODELS",
        "protocol": "wp04-walk-forward-v1",
        "asset": asset,
        "horizons": list(HORIZON_BARS),
        "config": config,
        "config_sha256": config_sha256,
        "fold_config": config["fold_config"],
        "fold_count": len(folds),
        "models": results,
        "by_regime": by_regime,
        "e1_probability_consistency": {
            horizon: {
                "n_compared": len(deltas),
                "mean_max_abs_probability_delta": sum(deltas) / len(deltas),
                "max_abs_probability_delta": max(deltas),
                "interpretation": "Recomputed E1 probabilities compared with stored live E1 probabilities; values are absolute probability-point differences.",
            }
            for horizon, deltas in sorted(e1_consistency.items()) if deltas
        },
        "folds": fold_summaries,
        "source_sha256": _hash_files(source_files),
        "limitations": [
            "The command reads only the supplied copied ledger root; it does not fetch or modify production data.",
            "E1 results begin only when resolved E1 outcomes and point-in-time ETF feature rows exist.",
            "Logistic regression uses the fixed technical and ETF feature schema with fold-local median imputation and scaling.",
            "Day-block bootstrap intervals are descriptive and require enough distinct test days.",
            "No model combination or promotion is performed.",
        ],
    }


class CounterLike(dict):
    def __missing__(self, key):
        return 0


def main(argv: list[str]) -> int:
    if len(argv) < 2:
        print("usage: python -m models.wp04_evaluate <copied-ledger-root> [asset]", file=sys.stderr)
        return 2
    root = Path(argv[1]).expanduser().resolve()
    asset = argv[2].upper() if len(argv) > 2 else "BTC"
    try:
        project_root = Path(__file__).resolve().parents[1]
        subprocess.run(
            ["cargo", "run", "--quiet", "--locked", "--bin", "cpx-verify", "--",
             str(root), asset],
            cwd=project_root,
            check=True,
            stdout=sys.stderr,
        )
        report = evaluate_ledger(root, asset)
    except Exception as exc:
        print(f"WP04 evaluation failed closed: {type(exc).__name__}: {exc}", file=sys.stderr)
        return 1
    print(json.dumps(report, sort_keys=True, indent=2, allow_nan=False))
    return 0 if report["status"] in ("SCORED", "NO_SCORABLE_MODELS", "INSUFFICIENT_DATA") else 1


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
