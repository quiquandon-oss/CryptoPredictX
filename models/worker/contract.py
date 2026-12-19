"""Versioned JSON contract for the mandatory Chronos + TimesFM model worker."""
from __future__ import annotations

import math
from typing import Any

SCHEMA_VERSION = 1
INTERVAL_MS = 15 * 60 * 1000
MIN_CONTEXT_BARS = 256
MAX_CONTEXT_BARS = 1024
ASSETS = {"BTC", "LINK", "ETH", "SOL", "HYPE"}
HORIZON_STEPS = {"1h": 4, "4h": 16, "24h": 96}


class ContractError(ValueError):
    """The input cannot be used for a point-in-time forecast."""


def validate_request(value: Any) -> dict[str, Any]:
    if not isinstance(value, dict) or value.get("schema_version") != SCHEMA_VERSION:
        raise ContractError("unsupported request schema")
    request_id = value.get("request_id")
    if not isinstance(request_id, str) or not request_id or len(request_id) > 128:
        raise ContractError("request_id is required and must be at most 128 characters")

    origin = value.get("forecast_origin_ms")
    cutoff = value.get("information_cutoff_ms")
    if (
        not isinstance(origin, int)
        or isinstance(origin, bool)
        or not isinstance(cutoff, int)
        or isinstance(cutoff, bool)
        or origin <= 0
        or origin != cutoff
    ):
        raise ContractError("forecast origin and information cutoff must be the same UTC millisecond")
    horizons = value.get("horizons")
    if horizons != ["1h", "4h", "24h"]:
        raise ContractError("all three governed horizons are required in canonical order")

    assets = value.get("assets")
    if not isinstance(assets, list) or not 1 <= len(assets) <= len(ASSETS):
        raise ContractError("assets must contain one to five eligible series")

    seen: set[str] = set()
    normalized_assets: list[dict[str, Any]] = []
    for item in assets:
        if not isinstance(item, dict):
            raise ContractError("asset entry must be an object")
        symbol = item.get("symbol")
        if not isinstance(symbol, str) or symbol not in ASSETS or symbol in seen:
            raise ContractError("asset symbol is unsupported or duplicated")
        seen.add(symbol)

        candles = item.get("candles")
        if not isinstance(candles, list) or len(candles) < MIN_CONTEXT_BARS:
            raise ContractError(f"{symbol}: at least {MIN_CONTEXT_BARS} closed 15-minute candles are required")
        if len(candles) > MAX_CONTEXT_BARS:
            candles = candles[-MAX_CONTEXT_BARS:]

        normalized: list[dict[str, float | int]] = []
        previous_close_time: int | None = None
        for candle in candles:
            if not isinstance(candle, dict):
                raise ContractError(f"{symbol}: candle must be an object")
            close_time = candle.get("close_time_ms")
            close = candle.get("close")
            if not isinstance(close_time, int) or isinstance(close_time, bool):
                raise ContractError(f"{symbol}: close_time_ms must be an integer")
            if not isinstance(close, (int, float)) or isinstance(close, bool):
                raise ContractError(f"{symbol}: close must be numeric")
            if not math.isfinite(float(close)) or float(close) <= 0:
                raise ContractError(f"{symbol}: close must be finite and positive")
            if previous_close_time is not None and close_time - previous_close_time != INTERVAL_MS:
                raise ContractError(f"{symbol}: missing, duplicated or out-of-order 15-minute candle")
            if close_time > cutoff:
                raise ContractError(f"{symbol}: input candle is newer than the information cutoff")
            previous_close_time = close_time
            normalized.append({"close_time_ms": close_time, "close": float(close)})

        if previous_close_time != cutoff:
            raise ContractError(f"{symbol}: last closed candle must end exactly at the information cutoff")
        normalized_assets.append({"symbol": symbol, "candles": normalized})

    return {
        "schema_version": SCHEMA_VERSION,
        "request_id": request_id,
        "forecast_origin_ms": origin,
        "information_cutoff_ms": cutoff,
        "horizons": list(HORIZON_STEPS),
        "assets": normalized_assets,
    }
