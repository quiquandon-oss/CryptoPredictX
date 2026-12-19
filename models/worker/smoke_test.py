"""One-shot CPU smoke test using the real Chronos-3 and TimesFM 2.5 checkpoints."""
from __future__ import annotations

import json
import math
import resource
import time
from pathlib import Path

from .contract import INTERVAL_MS, MAX_CONTEXT_BARS
from .worker import CHRONOS_REVISION, QUANTILE_LEVELS, TIMESFM_REVISION, ModelRuntime


def make_request() -> dict:
    bars = min(512, MAX_CONTEXT_BARS)
    cutoff = (1_800_000_000_000 // INTERVAL_MS) * INTERVAL_MS
    assets = []
    for asset_index, symbol in enumerate(("BTC", "LINK", "ETH", "SOL", "HYPE")):
        candles = []
        for i in range(bars):
            close_time = cutoff - (bars - 1 - i) * INTERVAL_MS
            close = 100.0 + asset_index * 10 + i * 0.015 + math.sin(i / 17.0) * 1.7
            candles.append({"close_time_ms": close_time, "close": close})
        assets.append({"symbol": symbol, "candles": candles})
    return {
        "schema_version": 1,
        "request_id": "cpu-smoke-20261213",
        "forecast_origin_ms": cutoff,
        "information_cutoff_ms": cutoff,
        "horizons": ["1h", "4h", "24h"],
        "assets": assets,
    }


def main() -> int:
    load_started = time.perf_counter()
    runtime = ModelRuntime()
    load_ms = round((time.perf_counter() - load_started) * 1000, 3)

    result = runtime.forecast(make_request())
    assert result["status"] == "COMPONENTS_READY", result.get("component_errors")
    assert result["model_versions"]["chronos_revision"] == CHRONOS_REVISION
    assert result["model_versions"]["timesfm_revision"] == TIMESFM_REVISION
    assert len(result["outputs"]) == 15
    for output in result["outputs"]:
        for component in ("chronos_log_return_quantiles", "timesfm_log_return_quantiles"):
            values = output[component]
            assert len(values) == len(QUANTILE_LEVELS)
            assert all(math.isfinite(value) for value in values)
            assert all(a <= b for a, b in zip(values, values[1:]))

    peak_rss_mb = round(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024, 2)
    summary = {
        "status": "PASS",
        "model_versions": result["model_versions"],
        "assets": 5,
        "outputs": len(result["outputs"]),
        "load_ms": load_ms,
        "inference_ms": result["diagnostics"]["inference_ms"],
        "component_load_s": result["diagnostics"]["load_s"],
        "component_inference_ms": result["diagnostics"]["component_inference_ms"],
        "context_bars": result["diagnostics"]["context_bars"],
        "peak_rss_mb": peak_rss_mb,
        "architecture": "amd64 CI runner; CPU only",
        "note": "Smoke evidence only; not an ARM64 or production capacity benchmark.",
    }
    Path("model-smoke-summary.json").write_text(json.dumps(summary, indent=2) + "\n")
    print(json.dumps(summary, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
