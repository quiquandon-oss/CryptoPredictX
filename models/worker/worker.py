"""Persistent JSON-lines worker. Both pretrained components are mandatory."""
from __future__ import annotations

import json
import math
import sys
import time
from importlib.metadata import version
from typing import Any

from .contract import HORIZON_STEPS, INTERVAL_MS, MAX_CONTEXT_BARS, ContractError, validate_request

CHRONOS_CHECKPOINT = "amazon/chronos-3-tiny"
TIMESFM_CHECKPOINT = "google/timesfm-2.5-200m-pytorch"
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
    """Load both models once and keep them resident for repeated forecast requests."""

    def __init__(self) -> None:
        import numpy as np
        import pandas as pd
        import torch
        import timesfm
        from chronos import Chronos3Pipeline

        torch.set_num_threads(max(1, min(4, torch.get_num_threads())))
        self.np = np
        self.pd = pd
        self.chronos = Chronos3Pipeline.from_pretrained(CHRONOS_CHECKPOINT, device_map="cpu")
        self.timesfm = timesfm.TimesFM_2p5_200M_torch.from_pretrained(TIMESFM_CHECKPOINT)
        self.timesfm.compile(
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
        self.versions = {
            "chronos_checkpoint": CHRONOS_CHECKPOINT,
            "chronos_package": version("chronos-forecasting"),
            "timesfm_checkpoint": TIMESFM_CHECKPOINT,
            "timesfm_package": version("timesfm"),
        }

    def forecast(self, raw_request: dict[str, Any]) -> dict[str, Any]:
        request = validate_request(raw_request)
        started = time.perf_counter()
        assets = request["assets"]
        cutoff = request["information_cutoff_ms"]
        current_log_close: dict[str, float] = {}
        context_values: list[list[float]] = []
        context_rows: list[dict[str, Any]] = []

        for asset in assets:
            symbol = asset["symbol"]
            candles = asset["candles"][-MAX_CONTEXT_BARS:]
            current_log_close[symbol] = math.log(candles[-1]["close"])
            values = [math.log(c["close"]) for c in candles]
            context_values.append(values)
            for candle, value in zip(candles, values):
                context_rows.append(
                    {
                        "asset": symbol,
                        "timestamp": self.pd.to_datetime(candle["close_time_ms"], unit="ms", utc=True),
                        "log_close": value,
                    }
                )

        # Chronos-3 returns probabilistic forecasts for all five series in one batch.
        context_frame = self.pd.DataFrame(context_rows)
        # Chronos-3's dataframe adapter views timestamps as int64 nanoseconds.
        # Pandas timezone-aware Series export as object arrays, so normalize
        # to naive UTC datetime64[ns] after preserving the UTC instant.
        context_frame["timestamp"] = self.pd.to_datetime(
            context_frame["timestamp"], utc=True
        ).dt.tz_localize(None)
        chronos_frame = self.chronos.predict_df(
            context_frame,
            prediction_length=96,
            quantile_levels=list(QUANTILE_LEVELS),
            id_column="asset",
            timestamp_column="timestamp",
            target="log_close",
        )
        chronos_quantile_columns = {
            level: _quantile_column(chronos_frame, level) for level in QUANTILE_LEVELS
        }

        # TimesFM 2.5 also runs as one batch. The first quantile channel is the
        # point/mean output; channels 1..9 are the 10th..90th percentiles.
        _, timesfm_quantiles = self.timesfm.forecast(
            horizon=96,
            inputs=[self.np.asarray(values, dtype=self.np.float32) for values in context_values],
        )

        outputs: list[dict[str, Any]] = []
        for asset_index, asset in enumerate(assets):
            symbol = asset["symbol"]
            series = chronos_frame[chronos_frame["asset"] == symbol].sort_values("timestamp")
            if len(series) < 96:
                raise RuntimeError(f"Chronos returned fewer than 96 steps for {symbol}")

            for horizon, step in HORIZON_STEPS.items():
                chronos_row = series.iloc[step - 1]
                chronos_values = [
                    float(chronos_row[chronos_quantile_columns[level]]) - current_log_close[symbol]
                    for level in QUANTILE_LEVELS
                ]
                timesfm_values = [
                    float(timesfm_quantiles[asset_index, step - 1, index]) - current_log_close[symbol]
                    for index in range(1, 10)
                ]
                outputs.append(
                    {
                        "asset": symbol,
                        "horizon": horizon,
                        "steps_15m": step,
                        "chronos_log_return_quantiles": _finite_ordered(chronos_values, "Chronos-3"),
                        "timesfm_log_return_quantiles": _finite_ordered(timesfm_values, "TimesFM 2.5"),
                    }
                )

        return {
            "schema_version": 1,
            "request_id": request["request_id"],
            "status": "COMPONENTS_READY",
            "forecast_origin_ms": request["forecast_origin_ms"],
            "information_cutoff_ms": cutoff,
            "quantile_levels": list(QUANTILE_LEVELS),
            "model_versions": self.versions,
            "outputs": outputs,
            "diagnostics": {
                "inference_ms": round((time.perf_counter() - started) * 1000, 3),
                "context_bars": {a["symbol"]: len(a["candles"]) for a in assets},
                "horizon_steps": dict(HORIZON_STEPS),
            },
        }


def main() -> int:
    try:
        runtime = ModelRuntime()
    except Exception as exc:  # Both components must load; no single-model fallback.
        print(json.dumps({"status": "NOT_READY", "reason": "MODEL_LOAD_FAILED", "detail": str(exc)}), flush=True)
        return 2

    print(json.dumps({"status": "READY", "model_versions": runtime.versions}), flush=True)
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
