import csv
import hashlib
import json
import math
import tempfile
import unittest
from contextlib import redirect_stdout
from io import StringIO
from unittest.mock import patch
import sys
from pathlib import Path
from datetime import datetime, timezone

from models.wp04_evaluate import (
    evaluate_ledger,
    main,
    _quantile_probabilities,
    _tilt_e1,
    _e1_consistency_delta,
    feature_values,
    fit_logistic_regression,
    predict_logistic,
    _hash_files,
    regime_labels,
)
from models.walk_forward import CLASSES, DAY_MS, HORIZON_BARS


class Wp04EvaluationTests(unittest.TestCase):
    def test_cli_keeps_verifier_output_off_json_stdout(self):
        output = StringIO()
        with patch("models.wp04_evaluate.subprocess.run") as run, \
             patch("models.wp04_evaluate.evaluate_ledger", return_value={"status": "INSUFFICIENT_DATA"}), \
             redirect_stdout(output):
            self.assertEqual(main(["wp04_evaluate", "/copied-ledger", "BTC"]), 0)
        self.assertIs(run.call_args.kwargs["stdout"], sys.stderr)
        self.assertEqual(json.loads(output.getvalue())["status"], "INSUFFICIENT_DATA")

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

    def test_e1_consistency_uses_same_origin_stored_b1_not_fold_prior(self):
        feature = {"status": "OK", "last_flow_age_days": 1, "flow_3d_usd_m": 750.0}
        b1 = {"probs": [0.25, 0.55, 0.20]}
        e1 = {"model_params": {"tilt_max": 0.10, "flow_scale_usd_m": 1000.0}}
        e1["probs"] = _tilt_e1(b1["probs"], feature, e1)
        self.assertAlmostEqual(_e1_consistency_delta(b1, e1, feature), 0.0, places=12)
        # A different fold-local B1 prior must not be used for this parity check.
        fold_prior = [0.60, 0.20, 0.20]
        self.assertNotEqual(_tilt_e1(fold_prior, feature, e1), e1["probs"])
        self.assertIsNone(_e1_consistency_delta(None, e1, feature))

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
                "quality_status": "ACCEPTED",
                "trend_probabilities": [0.6, 0.2, 0.2],
                "volatility_probabilities": [0.8, 0.2],
                "regime_calibration_status": "RULE_BASED_UNCALIBRATED",
            }]
        }
        self.assertEqual(
            regime_labels(origin, technical, origin + 100),
            ("BULLISH", "HIGH_VOLATILITY", "RULE_BASED_UNCALIBRATED"),
        )

    def test_source_file_hash_is_reproducible(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "2026-12.jsonl"
            path.write_text('{"record":"one"}\\n', encoding="utf-8")
            expected = hashlib.sha256(path.read_bytes()).hexdigest()
            self.assertEqual(_hash_files([path])[str(path)], expected)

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


    def test_end_to_end_fold_evaluates_baselines_challengers_and_etf_model_read_only(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            forecast_dir = root / "forecasts" / "BTC"
            outcome_dir = root / "outcomes" / "BTC"
            etf_dir = root / "features" / "etf" / "BTC"
            candle_dir = root / "candles" / "hyperliquid-perp" / "BTC" / "15m"
            for path in (forecast_dir, outcome_dir, etf_dir, candle_dir):
                path.mkdir(parents=True, exist_ok=True)

            origin0 = (1_700_000_000_000 // 900_000) * 900_000
            hours = 38 * 24
            forecast_rows = []
            outcome_rows = []
            etf_rows = []

            def iso(timestamp_ms):
                return datetime.fromtimestamp(timestamp_ms / 1000, tz=timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
            models = ("B0-always-neutral", "B1-class-prior", "B2-persistence",
                      "C1-chronos3-tiny", "C2-timesfm2.5")
            quantiles = [-0.02, -0.01, -0.005, -0.001, 0.0, 0.001, 0.005, 0.01, 0.02]

            for index in range(hours):
                origin = origin0 + index * 3_600_000
                for horizon, bars in HORIZON_BARS.items():
                    target = origin + bars * 15 * 60_000
                    realized = 0.001 * math.sin(index * 0.11 + bars * 0.01)
                    for model in models:
                        record_id = f"f-{index}-{horizon}-{model}"
                        forecast = {
                            "record_id": record_id, "origin_ms": origin, "horizon": horizon,
                            "model": model, "n_bars": bars, "sigma": 0.001,
                            "created_at_ms": origin + 100, "information_cutoff_ms": origin + 100,
                            "probs": [0.01, 0.01, 0.98],
                        }
                        if model.startswith("C1") or model.startswith("C2"):
                            forecast["quantiles"] = quantiles
                        forecast_rows.append(forecast)
                        outcome_rows.append({
                            "record_id": f"o-{record_id}", "forecast_record_id": record_id,
                            "origin_ms": origin, "horizon": horizon, "model": model,
                            "status": "RESOLVED", "log_return": realized,
                            "resolved_at_ms": target, "created_at_ms": target,
                        })

                    if horizon == "24h" and origin >= origin0 + 31 * DAY_MS:
                        record_id = f"f-{index}-{horizon}-E1-etf-flow"
                        forecast_rows.append({
                            "record_id": record_id, "origin_ms": origin, "horizon": horizon,
                            "model": "E1-etf-flow", "n_bars": bars, "sigma": 0.001,
                            "created_at": iso(origin + 2_000),
                            "model_params": {"tilt_max": 0.10, "flow_scale_usd_m": 1000.0},
                        })
                        outcome_rows.append({
                            "record_id": f"o-{record_id}", "forecast_record_id": record_id,
                            "origin_ms": origin, "horizon": horizon, "model": "E1-etf-flow",
                            "status": "RESOLVED", "log_return": realized,
                            "resolved_at_ms": target, "created_at_ms": target,
                        })
                        etf_rows.append({
                            "origin_ms": origin, "status": "OK",
                            "snapshot_first_seen_utc": iso(origin - DAY_MS),
                            "created_at": iso(origin + 1_000),
                            "flow_3d_usd_m": 1000.0, "last_flow_age_days": 1,
                        })

            with (forecast_dir / "2026-01.jsonl").open("w", encoding="utf-8") as handle:
                for row in forecast_rows:
                    handle.write(json.dumps(row) + "\n")
            with (outcome_dir / "2026-01.jsonl").open("w", encoding="utf-8") as handle:
                for row in outcome_rows:
                    handle.write(json.dumps(row) + "\n")
            with (etf_dir / "2026-01.jsonl").open("w", encoding="utf-8") as handle:
                for row in etf_rows:
                    handle.write(json.dumps(row) + "\n")

            first_open = origin0 - 96 * 900_000
            candle_path = candle_dir / "2026-01.csv"
            with candle_path.open("w", newline="", encoding="utf-8") as handle:
                writer = csv.writer(handle)
                writer.writerow(["open_time_ms", "close"])
                count = hours * 4 + 96
                for index in range(count):
                    open_time = first_open + index * 900_000
                    close = 100.0 * math.exp(0.00001 * index)
                    writer.writerow([open_time, close])

            before = {str(path.relative_to(root)): path.read_bytes()
                      for path in root.rglob("*") if path.is_file()}
            report = evaluate_ledger(root, "BTC")
            after = {str(path.relative_to(root)): path.read_bytes()
                     for path in root.rglob("*") if path.is_file()}

            self.assertEqual(report["status"], "SCORED")
            self.assertEqual(report["fold_count"], 1)
            self.assertEqual(before, after)
            scored = {(row["horizon"], row["model"]) for row in report["models"]}
            for horizon in HORIZON_BARS:
                for model in models:
                    self.assertIn((horizon, model), scored)
            self.assertIn(("24h", "E1-etf-flow"), scored)
            self.assertNotIn(("1h", "E1-etf-flow"), scored)
            self.assertTrue(report["config_sha256"])
            self.assertTrue(report["source_sha256"])


if __name__ == "__main__":
    unittest.main()
