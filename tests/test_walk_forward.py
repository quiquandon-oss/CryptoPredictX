import unittest

from models.walk_forward import (
    DAY_MS,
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


def sample(origin, log_return, *, horizon="1h", model="B0-always-neutral",
           sigma=0.01, status="RESOLVED", resolved_at=None, created_at=None):
    bars = {"1h": 4, "4h": 16, "24h": 96}[horizon]
    resolved = resolved_at if resolved_at is not None else origin + bars * 15 * 60_000
    return {
        "origin_ms": origin,
        "target_ms": origin + bars * 15 * 60_000,
        "horizon": horizon,
        "model": model,
        "status": status,
        "log_return": log_return,
        "sigma": sigma,
        "n_bars": bars,
        "resolved_at_ms": resolved,
        "created_at_ms": created_at if created_at is not None else resolved,
    }


class WalkForwardTests(unittest.TestCase):
    def test_folds_are_chronological_and_keep_embargo(self):
        first = 1_000 * DAY_MS
        last = first + 80 * DAY_MS
        folds = build_folds(first, last, train_days=30, test_days=7, step_days=7)
        self.assertGreaterEqual(len(folds), 6)
        for fold in folds:
            self.assertLess(fold["train_start_ms"], fold["train_cutoff_ms"])
            self.assertEqual(fold["test_start_ms"] - fold["train_cutoff_ms"], DAY_MS)
            self.assertLessEqual(fold["test_start_ms"], fold["test_end_ms"])
        for left, right in zip(folds, folds[1:]):
            self.assertLess(left["test_start_ms"], right["test_start_ms"])

    def test_training_rows_require_resolved_target_before_cutoff(self):
        fold = {
            "train_start_ms": 1_000_000,
            "train_cutoff_ms": 5_000_000,
            "test_start_ms": 5_000_000 + DAY_MS,
            "test_end_ms": 5_000_000 + 8 * DAY_MS,
        }
        eligible = sample(1_100_000, 0.001, resolved_at=4_700_000)
        late_target = sample(4_000_000, 0.001, resolved_at=5_000_001)
        unresolved = sample(1_200_000, 0.001, status="UNRESOLVED")
        delayed_record = sample(1_200_000, 0.001, resolved_at=4_800_000, created_at=5_100_000)
        other_horizon = sample(1_300_000, 0.001, horizon="4h")
        rows = [eligible, late_target, unresolved, delayed_record, other_horizon]
        selected = resolved_training_samples(rows, "1h", fold)
        self.assertEqual([row["origin_ms"] for row in selected], [1_100_000])

    def test_forecast_outcome_join_keeps_latest_exact_outcome_and_forecast_fields(self):
        forecast = {
            "record_id": "forecast-1",
            "origin_ms": 1_000_000,
            "horizon": "1h",
            "model": "B0-always-neutral",
            "sigma": 0.01,
            "n_bars": 4,
            "probs": [0.01, 0.01, 0.98],
        }
        earlier = {
            "record_id": "outcome-old",
            "forecast_record_id": "forecast-1",
            "origin_ms": 1_000_000,
            "horizon": "1h",
            "model": "B0-always-neutral",
            "status": "UNRESOLVED",
        }
        latest = {
            "record_id": "outcome-new",
            "forecast_record_id": "forecast-1",
            "origin_ms": 1_000_000,
            "horizon": "1h",
            "model": "B0-always-neutral",
            "status": "RESOLVED",
            "log_return": 0.002,
            "resolved_at_ms": 4_600_000,
        }
        joined = join_forecasts_outcomes([forecast], [earlier, latest])
        self.assertEqual(len(joined), 1)
        self.assertEqual(joined[0]["record_id"], "outcome-new")
        self.assertEqual(joined[0]["sigma"], 0.01)
        self.assertEqual(joined[0]["log_return"], 0.002)
        self.assertEqual(joined[0]["model"], "B0-always-neutral")

    def test_forecast_outcome_join_excludes_superseded_forecast_revision(self):
        old = {
            "record_id": "forecast-old", "origin_ms": 1_000_000, "horizon": "1h",
            "model": "B0-always-neutral", "created_at_ms": 100, "sigma": 0.01,
        }
        latest = {
            "record_id": "forecast-latest", "origin_ms": 1_000_000, "horizon": "1h",
            "model": "B0-always-neutral", "created_at_ms": 200, "sigma": 0.02,
        }
        old_outcome = {
            "record_id": "outcome-old", "forecast_record_id": "forecast-old",
            "origin_ms": 1_000_000, "horizon": "1h", "model": "B0-always-neutral",
            "status": "RESOLVED", "log_return": 0.001,
        }
        latest_outcome = {
            "record_id": "outcome-latest", "forecast_record_id": "forecast-latest",
            "origin_ms": 1_000_000, "horizon": "1h", "model": "B0-always-neutral",
            "status": "RESOLVED", "log_return": 0.002,
        }
        joined = join_forecasts_outcomes([old, latest], [old_outcome, latest_outcome])
        self.assertEqual(len(joined), 1)
        self.assertEqual(joined[0]["record_id"], "outcome-latest")
        self.assertEqual(joined[0]["sigma"], 0.02)
        self.assertEqual(joined[0]["log_return"], 0.002)

    def test_legacy_iso_outcome_timestamps_are_used_for_training_and_test(self):
        from datetime import datetime, timezone

        def iso(ms):
            return datetime.fromtimestamp(ms / 1000, tz=timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

        origin = 2_000_000
        target = origin + 4 * 15 * 60_000
        resolved = target + 2_000
        legacy = {
            "origin_ms": origin, "target_utc": iso(target), "horizon": "1h",
            "model": "B0-always-neutral", "status": "RESOLVED",
            "log_return": 0.002, "sigma": 0.01, "n_bars": 4,
            "resolved_at": iso(resolved),
        }
        train_fold = {
            "train_start_ms": origin - 1, "train_cutoff_ms": resolved + 1,
            "test_start_ms": resolved + 1 + DAY_MS,
            "test_end_ms": resolved + 8 * DAY_MS,
        }
        selected = resolved_training_samples([legacy], "1h", train_fold)
        self.assertEqual(len(selected), 1)
        self.assertEqual(selected[0]["origin_ms"], origin)

        test_fold = {"test_start_ms": origin, "test_end_ms": origin + DAY_MS}
        scored = fold_test_rows([legacy], "1h", test_fold, k=0.5)
        self.assertEqual(len(scored), 1)
        self.assertEqual(scored[0]["label"], "UP")

    def test_legacy_iso_outcome_is_joined_and_used_as_availability_time(self):
        from datetime import datetime, timezone

        def iso(ms):
            return datetime.fromtimestamp(ms / 1000, tz=timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

        origin = 3_000_000
        target = origin + 4 * 15 * 60_000
        resolved = target + 1_000
        forecast = {"record_id": "legacy-f", "origin_ms": origin, "horizon": "1h",
                    "model": "B0-always-neutral", "sigma": 0.01, "n_bars": 4}
        outcome = {"origin_ms": origin, "target_utc": iso(target), "resolved_at": iso(resolved),
                   "horizon": "1h", "model": "B0-always-neutral", "status": "RESOLVED",
                   "log_return": 0.002}
        joined = join_forecasts_outcomes([forecast], [outcome])
        self.assertEqual(len(joined), 1)
        self.assertEqual(joined[0]["sigma"], 0.01)

    def test_neutral_band_uses_training_only_33rd_percentile(self):
        rows = [
            sample(1_000_000, 0.01, sigma=0.01),  # normalized 0.5
            sample(2_000_000, 0.02, sigma=0.01),  # normalized 1.0
            sample(3_000_000, 0.03, sigma=0.01),  # normalized 1.5
            sample(4_000_000, 0.04, sigma=0.01),  # normalized 2.0
        ]
        k = fit_neutral_band_k(rows, "1h")
        self.assertAlmostEqual(k, 1.0, places=12)
        self.assertEqual(label_return(0.01, 0.01, k, 4), "NEUTRAL")
        self.assertEqual(label_return(0.021, 0.01, k, 4), "UP")
        self.assertEqual(label_return(-0.021, 0.01, k, 4), "DOWN")

    def test_class_prior_uses_fold_labels_and_smoothing(self):
        rows = [
            sample(1_000_000, 0.02),
            sample(2_000_000, -0.02),
            sample(3_000_000, 0.0),
        ]
        probs = class_prior(rows, "1h", k=0.5)
        self.assertEqual(len(probs), 3)
        self.assertAlmostEqual(sum(probs), 1.0)
        self.assertTrue(all(value > 0 for value in probs))
        self.assertGreater(probs[0], 0)
        self.assertGreater(probs[1], 0)
        self.assertGreater(probs[2], 0)

    def test_fold_test_rows_freezes_k_for_test_labels(self):
        fold = {"test_start_ms": 2_000_000, "test_end_ms": 5_000_000}
        rows = [
            sample(2_100_000, 0.02),
            sample(3_100_000, -0.02),
            sample(5_000_000, 0.02),
        ]
        selected = fold_test_rows(rows, "1h", fold, k=0.5)
        self.assertEqual(len(selected), 2)
        self.assertEqual([row["label"] for row in selected], ["UP", "DOWN"])

    def test_metrics_include_multiclass_scores(self):
        rows = [
            {"label": "UP", "probs": [0.8, 0.1, 0.1]},
            {"label": "DOWN", "probs": [0.7, 0.2, 0.1]},
            {"label": "NEUTRAL", "probs": [0.1, 0.1, 0.8]},
        ]
        result = evaluate_predictions(rows)
        self.assertEqual(result["n"], 3)
        self.assertAlmostEqual(result["accuracy"], 2 / 3)
        self.assertAlmostEqual(result["balanced_accuracy"], 2 / 3)
        self.assertIsNotNone(result["mcc"])
        self.assertGreater(result["brier"], 0)
        self.assertGreater(result["log_loss"], 0)
        self.assertIn("NEUTRAL", result["precision"])
        self.assertIn("UP", result["recall"])

    def test_bootstrap_is_deterministic_and_day_blocked(self):
        rows = []
        for day in range(3):
            origin = (20_000 + day) * DAY_MS
            rows.extend([
                {"origin_ms": origin, "label": "UP", "probs": [0.8, 0.1, 0.1]},
                {"origin_ms": origin + 1_000, "label": "DOWN", "probs": [0.1, 0.8, 0.1]},
            ])
        first = block_bootstrap_interval(rows, "balanced_accuracy", samples=50, seed=7)
        second = block_bootstrap_interval(rows, "balanced_accuracy", samples=50, seed=7)
        self.assertEqual(first, second)
        self.assertEqual(first["n_days"], 3)
        self.assertEqual(first["samples"], 50)
        self.assertLessEqual(first["lower_95"], first["upper_95"])

    def test_invalid_probabilities_are_not_scored(self):
        rows = [
            {"label": "UP", "probs": [0.8, 0.1, 0.1]},
            {"label": "DOWN", "probs": [0.2, 0.2, 0.2]},
            {"label": "NEUTRAL", "probs": [float("nan"), 0.0, 1.0]},
        ]
        result = evaluate_predictions(rows)
        self.assertEqual(result["n"], 1)


if __name__ == "__main__":
    unittest.main()
