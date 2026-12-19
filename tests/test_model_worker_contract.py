import unittest

from models.worker.contract import (
    HORIZON_STEPS,
    INTERVAL_MS,
    MIN_CONTEXT_BARS,
    ContractError,
    validate_request,
)


def valid_request():
    cutoff = 1_800_000_000_000
    candles = [
        {"close_time_ms": cutoff - (MIN_CONTEXT_BARS - 1 - i) * INTERVAL_MS, "close": 100.0 + i / 100}
        for i in range(MIN_CONTEXT_BARS)
    ]
    return {
        "schema_version": 1,
        "request_id": "test-001",
        "forecast_origin_ms": cutoff,
        "information_cutoff_ms": cutoff,
        "horizons": ["1h", "4h", "24h"],
        "assets": [{"symbol": "BTC", "candles": candles}],
    }


class ModelWorkerContractTests(unittest.TestCase):
    def test_accepts_closed_contiguous_series(self):
        request = validate_request(valid_request())
        self.assertEqual(request["horizons"], ["1h", "4h", "24h"])
        self.assertEqual(len(request["assets"][0]["candles"]), MIN_CONTEXT_BARS)

    def test_horizon_steps_are_fixed(self):
        self.assertEqual(HORIZON_STEPS, {"1h": 4, "4h": 16, "24h": 96})

    def test_rejects_mismatched_origin_and_cutoff(self):
        request = valid_request()
        request["forecast_origin_ms"] += 1
        with self.assertRaises(ContractError):
            validate_request(request)

    def test_rejects_incomplete_horizon_set(self):
        request = valid_request()
        request["horizons"] = ["1h", "4h"]
        with self.assertRaises(ContractError):
            validate_request(request)

    def test_rejects_gap_or_duplicate_interval(self):
        request = valid_request()
        request["assets"][0]["candles"][100]["close_time_ms"] += 1
        with self.assertRaises(ContractError):
            validate_request(request)

    def test_rejects_future_candle(self):
        request = valid_request()
        request["assets"][0]["candles"][-1]["close_time_ms"] += INTERVAL_MS
        with self.assertRaises(ContractError):
            validate_request(request)

    def test_rejects_non_positive_price(self):
        request = valid_request()
        request["assets"][0]["candles"][-1]["close"] = 0
        with self.assertRaises(ContractError):
            validate_request(request)

    def test_rejects_unsupported_or_duplicate_asset(self):
        request = valid_request()
        request["assets"].append(request["assets"][0])
        with self.assertRaises(ContractError):
            validate_request(request)


if __name__ == "__main__":
    unittest.main()
