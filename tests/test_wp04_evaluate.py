import hashlib
import json
import tempfile
import unittest
from pathlib import Path

from models.wp04_evaluate import (
    _quantile_probabilities,
    _tilt_e1,
    feature_values,
    fit_logistic_regression,
    predict_logistic,
    read_jsonl_dir,
    regime_labels,
)
from models.walk_forward import CLASSES


class Wp04EvaluationTests(unittest.TestCase):
    def test_quantile_probabilities_use_supplied_fold_band(self):
        quantiles = [-0.05, -0.03, -0.02, -0.01, 0.0, 0.01, 0.02, 0.03, 0.05]
        probs = _quantile_probabilities(quantiles, 0.01)
        self.assertIsNotNone(probs)
        self.assertAlmostEqual(sum(probs), 1.0)
        self.assertTrue(all(value >= 0.01 for value in probs))
        self.assertIsNone(_quantile_probabilities([0.0, 0.2, 0.1, 0.3, 0.4, 0.5, 0.6, 0.7, 0.8], 0.01))

    def test_e1_uses_approved_flow_tilt_and_rejects_stale_features(self):
        base = [0.30, 0.40, 0.30]
        feature = {"status": "OK", "last_flow_age_days": 1, "flow_3d_usd_m": 1000.0}
        forecast = {"model_params": {"tilt_max": 0.10, "flow_scale_usd_m": 1000.0}}
        probs = _tilt_e1(base, feature, forecast)
        self.assertGreater(probs[0], base[0])
        self.assertLess(probs[1], base[1])
        self.assertEqual(probs[2], base[2])
        self.assertAlmostEqual(sum(probs), 1.0)
        stale = {**feature, "last_flow_age_days": 5}
        self.assertIsNone(_tilt_e1(base, stale, forecast))
        self.assertIsNone(_tilt_e1(base, {"status": "NO_DATA"}, forecast))

    def test_features_respect_snapshot_first_seen_and_information_cutoff(self):
        origin = 1_767_225_600_000  # 2026-01-01T00:00:00Z
        technical = {
            origin: [{
                "quality_status": "ACCEPTED",
                "created_at_ms": origin + 300,
                "information_cutoff_ms": origin + 250,
                "features": {"ret_15m": 0.01},
            }]
        }
        etf = {
            origin: [{
                "status": "OK",
                "snapshot_first_seen_utc": "2026-01-01T00:00:00Z",
                "created_at": "2026-01-01T00:00:00Z",
                "flow_3d_usd_m": 125.0,
                "last_flow_age_days": 1,
            }]
        }
        too_early = feature_values(origin, technical, etf, asof_ms=origin - 1)
        self.assertIsNone(too_early["ret_15m"])
        self.assertIsNone(too_early["flow_3d_usd_m"])
        available = feature_values(origin, technical, etf, asof_ms=origin + 1_000)
        self.assertEqual(available["ret_15m"], 0.01)
        self.assertEqual(available["flow_3d_usd_m"], 125.0)

    def test_regime_breakdown_keeps_uncalibrated_status_visible(self):
        origin = 1_767_225_600_000
        technical = {
            origin: [{
                "created_at_ms": origin + 10,
                "information_cutoff_ms": origin + 10,
                "trend_probabilities": [0.6, 0.2, 0.2],
                "volatility_probabilities": [0.8, 0.2],
                "regime_calibration_status": "RULE_BASED_UNCALIBRATED",
            }]
        }
        self.assertEqual(
            regime_labels(origin, technical, origin + 100),
            ("BULLISH", "HIGH_VOLATILITY", "RULE_BASED_UNCALIBRATED"),
        )

    def test_read_jsonl_dir_rejects_tampered_sealed_record(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "2026-12.jsonl"
            payload = {"record_id": "record-1", "value": 1.25}
            canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"),
                                   ensure_ascii=False, allow_nan=False).encode("utf-8")
            record = {**payload, "record_hash": hashlib.sha256(canonical).hexdigest()}
            path.write_text(json.dumps(record) + "\n", encoding="utf-8")
            self.assertEqual(len(read_jsonl_dir(Path(directory))), 1)
            record["value"] = 2.5
            path.write_text(json.dumps(record) + "\n", encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "record_hash mismatch"):
                read_jsonl_dir(Path(directory))

    def test_logistic_regression_is_deterministic_and_probabilities_are_valid(self):
        vectors = [[float(i) / 10.0] for i in range(-30, 31)]
        labels = ["DOWN" if vector[0] < -0.5 else "NEUTRAL" if vector[0] <= 0.5 else "UP"
                  for vector in vectors]
        first = fit_logistic_regression(vectors, labels, epochs=80, min_samples=50)
        second = fit_logistic_regression(vectors, labels, epochs=80, min_samples=50)
        self.assertEqual(first, second)
        probs = predict_logistic(first, [2.0])
        self.assertEqual(len(probs), len(CLASSES))
        self.assertAlmostEqual(sum(probs), 1.0)
        self.assertTrue(all(0 <= value <= 1 for value in probs))
        self.assertGreater(probs[0], probs[1])


if __name__ == "__main__":
    unittest.main()
