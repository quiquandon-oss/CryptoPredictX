"""Persistent JSON-lines worker.

Chronos-3 and TimesFM 2.5 are loaded and run independently: a failure in one
component is reported for that component only and never replaced by the other.
"""
from __future__ import annotations

import json
import math
import sys
import time
from importlib.metadata import version
from typing import Any

from .contract import HORIZON_STEPS, INTERVAL_MS, MAX_CONTEXT_BARS, ContractError, validate_request

CHRONOS_CHECKPOINT = "amazon/chronos-3-tiny"
# Immutable Hugging Face commit revisions (pinned 19 Dec 2026).
CHRONOS_REVISION = "54f1ce6f9b179e4d276c025ba91ccb17c93df235"
TIMESFM_CHECKPOINT = "google/timesfm-2.5-200m-pytorch"
TIMESFM_REVISION = "1d952420fba87f3c6dee4f240de0f1a0fbc790e3"
COMPONENTS = ("chronos", "timesfm")
QUANTILE_LEVELS = (0.1, 0.2, 0.3, 0.4, 0.5, 0.6, 0.7, 0.8, 0.9)


def _quantile_column(frame: Any, level: float) -> str | float:
    for column in frame.columns:
        try:
            if abs(float(column) - level) < 1e-9:
                return column
        except (TypeError, ValueError):
            continue
    raise RuntimeError(f"Chronos output is missing quantile {level}")


def _finite_ordered(values: list[float], component: str) -> list[float]:
    if len(values) != len(QUANTILE_LEVELS) or any(not math.isfinite(v) for v in values):
        raise RuntimeError(f"{component} returned invalid quantiles")
    if any(a > b for a, b in zip(values, values[1:])):
        raise RuntimeError(f"{component} returned crossing quantiles")
    return values


class ModelRuntime:
    """Load each model once and keep it resident. Components are independent:
    `load_errors` / `component_errors` name the component that failed."""

    def __init__(self) -> None:
        import numpy as np
        import pandas as pd
        import torch

        torch.set_num_threads(max(1, min(4, torch.get_num_threads())))
        self.np = np
        self.pd = pd
        self.chronos: Any = None
        self.timesfm: Any = None
        self.load_errors: dict[str, str] = {}
        self.load_s: dict[str, float] = {}
        self.versions: dict[str, str] = {}
        for name, loader in (("chronos", self._load_chronos), ("timesfm", self._load_timesfm)):
            started = time.perf_counter()
            try:
                loader()
            except Exception as exc:  # reported per component, no substitution
                self.load_errors[name] = f"{type(exc).__name__}: {exc}"
            self.load_s[name] = round(time.perf_counter() - started, 3)

    def _load_chronos(self) -> None:
        from chronos import Chronos3Pipeline

        self.chronos = Chronos3Pipeline.from_pretrained(
            CHRONOS_CHECKPOINT, revision=CHRONOS_REVISION, device_map="cpu"
        )
        self.versions.update(
            chronos_checkpoint=CHRONOS_CHECKPOINT,
            chronos_revision=CHRONOS_REVISION,
            chronos_package=version("chronos-forecasting"),
        )

    def _load_timesfm(self) -> None:
        import timesfm

        model = timesfm.TimesFM_2p5_200M_torch.from_pretrained(
            TIMESFM_CHECKPOINT, revision=TIMESFM_REVISION
        )
        model.compile(
            timesfm.ForecastConfig(
                max_context=MAX_CONTEXT_BARS,
                max_horizon=96,
                normalize_inputs=True,
                use_continuous_quantile_head=True,
                force_flip_invariance=True,
                infer_is_positive=False,
                fix_quantile_crossing=True,
            )
        )
        self.timesfm = model
        self.versions.update(
            timesfm_checkpoint=TIMESFM_CHECKPOINT,
            timesfm_revision=TIMESFM_REVISION,
            timesfm_package=version("timesfm"),
        )

    def ready(self) -> list[str]:
        return [n for n in COMPONENTS if n not in self.load_errors]

    def _chronos_quantiles(self, assets: list[dict[str, Any]], logs: dict[str, float]) -> dict[tuple[str, str], list[float]]:
        rows = []
        for asset in assets:
            for candle in asset["candles"][-MAX_CONTEXT_BARS:]:
                rows.append({
                    "asset": asset["symbol"],
                    "timestamp": self.pd.to_datetime(candle["close_time_ms"], unit="ms", utc=True),
                    "log_close": math.log(candle["close"]),
                })
        frame = self.pd.DataFrame(rows)
        # Chronos-3's dataframe adapter needs naive UTC datetime64[ns].
        frame["timestamp"] = self.pd.to_datetime(frame["timestamp"], utc=True).dt.tz_localize(None)
        out_frame = self.chronos.predict_df(
            frame,
            prediction_length=96,
            quantile_levels=list(QUANTILE_LEVELS),
            id_column="asset",
            timestamp_column="timestamp",
            target="log_close",
        )
        columns = {level: _quantile_column(out_frame, level) for level in QUANTILE_LEVELS}
        out: dict[tuple[str, str], list[float]] = {}
        for asset in assets:
            symbol = asset["symbol"]
            series = out_frame[out_frame["asset"] == symbol].sort_values("timestamp")
            if len(series) < 96:
                raise RuntimeError(f"Chronos returned fewer than 96 steps for {symbol}")
            for horizon, step in HORIZON_STEPS.items():
                row = series.iloc[step - 1]
                values = [float(row[columns[level]]) - logs[symbol] for level in QUANTILE_LEVELS]
                out[(symbol, horizon)] = _finite_ordered(values, "Chronos-3")
        return out

    def _timesfm_quantiles(self, assets: list[dict[str, Any]], logs: dict[str, float]) -> dict[tuple[str, str], list[float]]:
        inputs = [
            self.np.asarray([math.log(c["close"]) for c in a["candles"][-MAX_CONTEXT_BARS:]], dtype=self.np.float32)
            for a in assets
        ]
        # Channel 0 is the point/mean output; channels 1..9 are the 10th..90th percentiles.
        _, quantiles = self.timesfm.forecast(horizon=96, inputs=inputs)
        out: dict[tuple[str, str], list[float]] = {}
        for index, asset in enumerate(assets):
            symbol = asset["symbol"]
            for horizon, step in HORIZON_STEPS.items():
                values = [float(quantiles[index, step - 1, q]) - logs[symbol] for q in range(1, 10)]
                out[(symbol, horizon)] = _finite_ordered(values, "TimesFM 2.5")
        return out

    def forecast(self, raw_request: dict[str, Any]) -> dict[str, Any]:
        request = validate_request(raw_request)
        started = time.perf_counter()
        assets = request["assets"]
        logs = {a["symbol"]: math.log(a["candles"][-1]["close"]) for a in assets}
        results: dict[str, dict[tuple[str, str], list[float]]] = {}
        errors: dict[str, str] = dict(self.load_errors)
        inference_ms: dict[str, float] = {}
        for name, run in (("chronos", self._chronos_quantiles), ("timesfm", self._timesfm_quantiles)):
            if name in errors:
                continue
            t0 = time.perf_counter()
            try:
                results[name] = run(assets, logs)
            except Exception as exc:  # this component only
                errors[name] = f"{type(exc).__name__}: {exc}"
            inference_ms[name] = round((time.perf_counter() - t0) * 1000, 3)

        outputs: list[dict[str, Any]] = []
        for asset in assets:
            for horizon, step in HORIZON_STEPS.items():
                key = (asset["symbol"], horizon)
                outputs.append({
                    "asset": asset["symbol"],
                    "horizon": horizon,
                    "steps_15m": step,
                    "chronos_log_return_quantiles": results.get("chronos", {}).get(key),
                    "timesfm_log_return_quantiles": results.get("timesfm", {}).get(key),
                })

        status = "COMPONENTS_READY" if not errors else ("PARTIAL" if results else "NO_PREDICTION")
        return {
            "schema_version": 1,
            "request_id": request["request_id"],
            "status": status,
            "forecast_origin_ms": request["forecast_origin_ms"],
            "information_cutoff_ms": request["information_cutoff_ms"],
            "quantile_levels": list(QUANTILE_LEVELS),
            "model_versions": dict(self.versions),
            "component_errors": errors,
            "outputs": outputs,
            "diagnostics": {
                "load_s": dict(self.load_s),
                "inference_ms": round((time.perf_counter() - started) * 1000, 3),
                "component_inference_ms": inference_ms,
                "context_bars": {a["symbol"]: len(a["candles"]) for a in assets},
                "horizon_steps": dict(HORIZON_STEPS),
            },
        }


def main() -> int:
    try:
        runtime = ModelRuntime()
    except Exception as exc:
        print(json.dumps({"status": "NOT_READY", "reason": "RUNTIME_LOAD_FAILED", "detail": str(exc)}), flush=True)
        return 2
    if not runtime.ready():
        print(json.dumps({"status": "NOT_READY", "reason": "MODEL_LOAD_FAILED", "load_errors": runtime.load_errors}), flush=True)
        return 2

    print(json.dumps({"status": "READY", "components": runtime.ready(), "load_errors": runtime.load_errors,
                      "model_versions": runtime.versions}), flush=True)
    for line in sys.stdin:
        if not line.strip():
            continue
        request: Any = None
        try:
            request = json.loads(line)
            response = runtime.forecast(request)
        except ContractError as exc:
            response = {
                "schema_version": 1,
                "request_id": request.get("request_id") if isinstance(request, dict) else None,
                "status": "NO_PREDICTION",
                "reason": "INPUT_CONTRACT_REJECTED",
                "detail": str(exc),
            }
        except Exception as exc:
            response = {
                "schema_version": 1,
                "request_id": request.get("request_id") if isinstance(request, dict) else None,
                "status": "NO_PREDICTION",
                "reason": "MODEL_COMPONENT_FAILURE",
                "detail": str(exc),
            }
        print(json.dumps(response, separators=(",", ":"), allow_nan=False), flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
