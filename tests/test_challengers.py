import json
import tempfile
import unittest
from pathlib import Path

from models import challengers as c

I = c.INTERVAL_MS
ORIGIN = 1_800_003_600_000 - (1_800_003_600_000 % c.HOUR_MS)


class CdfAndProbs(unittest.TestCase):
    def test_cdf_hits_the_deciles(self):
        q = [x / 100 for x in range(-4, 5)]  # -0.04 .. 0.04
        for level, x in zip(c.LEVELS, q):
            self.assertAlmostEqual(c.cdf(x, q), level)
        self.assertEqual(c.cdf(-1.0, q), 0.0)
        self.assertEqual(c.cdf(1.0, q), 1.0)

    def test_flat_segment_is_a_step(self):
        q = [-0.02, -0.01, 0, 0, 0, 0, 0, 0.01, 0.02]
        self.assertAlmostEqual(c.cdf(-1e-9, q), 0.3, places=6)
        self.assertEqual(c.cdf(0.0, q), 0.7)

    def test_rejects_crossing_quantiles(self):
        with self.assertRaises(ValueError):
            c.cdf(0.0, [0.0, -0.1] + [0.0] * 7)

    def test_class_probs_valid_and_symmetric(self):
        q = [x / 100 for x in range(-4, 5)]
        p = c.class_probs(q, 0.01)
        self.assertAlmostEqual(sum(p), 1.0)
        self.assertTrue(all(x >= c.EPS for x in p))
        self.assertAlmostEqual(p[0], p[1])
        # Wide band: almost all NEUTRAL. Shifted up: UP wins.
        self.assertGreater(c.class_probs(q, 1.0)[2], 0.95)
        self.assertEqual(max(range(3), key=c.class_probs([x + 0.05 for x in q], 0.01).__getitem__), 0)


class LedgerPlumbing(unittest.TestCase):
    def setUp(self):
        self.root = Path(tempfile.mkdtemp())

    def write_bars(self, n, gap_at=None):
        d = self.root / "candles" / c.SOURCE / "BTC" / "15m"
        d.mkdir(parents=True)
        with (d / "2027-01.csv").open("w") as f:
            f.write("open_time_utc,open_time_ms,open,high,low,close,volume,trades,first_seen_utc\n")
            for j in range(n + 4):  # 4 bars AFTER the origin must never be used
                end = ORIGIN - (n - 1 - j) * I
                if end == gap_at:
                    continue
                f.write(f"x,{end - I},1,1,1,{100 + j},1,1,x\n")

    def write_baselines(self, origin, extra_models=()):
        d = self.root / "forecasts" / "BTC"
        d.mkdir(parents=True, exist_ok=True)
        rows = []
        for h, n in (("1h", 4), ("4h", 16), ("24h", 96)):
            for m in ("B0-always-neutral", *extra_models):
                rows.append({"origin_ms": origin, "horizon": h, "n_bars": n, "model": m,
                             "band": 0.01, "k": 0.3, "sigma": 0.004, "n_train": 600,
                             "target_utc": "t"})
        (d / "2027-01.jsonl").write_text("".join(json.dumps(r) + "\n" for r in rows))

    def test_context_ends_at_origin_and_stops_at_gap(self):
        self.write_bars(1100)
        ctx = c.context(c.read_bars(self.root, "BTC"), ORIGIN)
        self.assertEqual(len(ctx), c.CONTEXT_BARS)
        self.assertEqual(ctx[-1]["close_time_ms"], ORIGIN)
        self.assertTrue(all(x["close_time_ms"] <= ORIGIN for x in ctx))

    def test_context_stops_at_gap(self):
        self.write_bars(600, gap_at=ORIGIN - 300 * I)
        ctx = c.context(c.read_bars(self.root, "BTC"), ORIGIN)
        self.assertEqual(len(ctx), 300)

    def test_plan_once_per_origin(self):
        self.write_baselines(ORIGIN)
        origin, base, existing = c.plan(self.root, "BTC")
        self.assertEqual(origin, ORIGIN)
        self.assertEqual(set(base), {"1h", "4h", "24h"})
        self.assertEqual(existing, set())
        self.write_baselines(ORIGIN, extra_models=(c.MODELS["chronos"],))
        origin, base, existing = c.plan(self.root, "BTC")
        self.assertEqual(existing, {(h, c.MODELS["chronos"]) for h in ("1h", "4h", "24h")})
        self.write_baselines(ORIGIN, extra_models=(c.MODELS["chronos"], c.MODELS["timesfm"]))
        self.assertIsNone(c.plan(self.root, "BTC"))

    def test_partial_horizon_retries_only_missing_component_pairs(self):
        self.write_baselines(ORIGIN)
        d = self.root / "forecasts" / "BTC" / "2027-01.jsonl"
        with d.open("a") as f:
            for h, models in {
                "1h": (c.MODELS["chronos"], c.MODELS["timesfm"]),
                "4h": (c.MODELS["chronos"],),
            }.items():
                for model in models:
                    f.write(json.dumps({"origin_ms": ORIGIN, "horizon": h, "model": model}) + "\n")
        _, base, existing = c.plan(self.root, "BTC")
        self.assertEqual(existing, {
            ("1h", c.MODELS["chronos"]), ("1h", c.MODELS["timesfm"]),
            ("4h", c.MODELS["chronos"]),
        })
        q = [x / 100 for x in range(-4, 5)]
        result = {"model_versions": {"v": 1}, "outputs": [
            {"horizon": h, "chronos_log_return_quantiles": q, "timesfm_log_return_quantiles": q}
            for h in ("1h", "4h", "24h")]}
        rows = c.records(ORIGIN, base, result, "BTC", "now", existing)
        pairs = {(r["horizon"], r["model"]) for r in rows if r["model"] in c.MODELS.values()}
        self.assertNotIn(("1h", c.MODELS["chronos"]), pairs)
        self.assertNotIn(("1h", c.MODELS["timesfm"]), pairs)
        self.assertNotIn(("4h", c.MODELS["chronos"]), pairs)
        self.assertIn(("4h", c.MODELS["timesfm"]), pairs)
        self.assertIn(("24h", c.MODELS["chronos"]), pairs)
        self.assertIn(("24h", c.MODELS["timesfm"]), pairs)

    def test_both_components_failing_keeps_origin_retryable(self):
        self.write_baselines(ORIGIN)
        origin, base, existing = c.plan(self.root, "BTC")
        self.assertEqual(existing, set())
        result = {"model_versions": {"v": 1}, "outputs": [
            {"horizon": h, "chronos_log_return_quantiles": None, "timesfm_log_return_quantiles": None}
            for h in ("1h", "4h", "24h")]}
        self.assertEqual(c.records(origin, base, result, "BTC", "now", existing), [])
        # no failed component is written as a completed forecast
        self.assertIsNotNone(c.plan(self.root, "BTC"))

    def test_existing_c3_does_not_block_missing_components(self):
        self.write_baselines(ORIGIN, extra_models=(c.MODELS["combined"],))
        plan = c.plan(self.root, "BTC")
        self.assertIsNotNone(plan)
        _, base, existing = plan
        self.assertEqual(existing, {(h, c.MODELS["combined"]) for h in ("1h", "4h", "24h")})
        q = [x / 100 for x in range(-4, 5)]
        result = {"model_versions": {"v": 1}, "outputs": [
            {"horizon": h, "chronos_log_return_quantiles": q, "timesfm_log_return_quantiles": q}
            for h in ("1h", "4h", "24h")]}
        rows = c.records(ORIGIN, base, result, "BTC", "now", existing)
        models = {r["model"] for r in rows}
        self.assertIn(c.MODELS["chronos"], models)
        self.assertIn(c.MODELS["timesfm"], models)
        self.assertNotIn(c.MODELS["combined"], models)

    def test_records_use_the_baseline_band(self):
        self.write_baselines(ORIGIN)
        _, base, existing = c.plan(self.root, "BTC")
        q = [x / 100 for x in range(-4, 5)]
        result = {"model_versions": {"v": 1}, "outputs": [
            {"horizon": h, "chronos_log_return_quantiles": q, "timesfm_log_return_quantiles": q}
            for h in ("1h", "4h", "24h")]}
        rows = c.records(ORIGIN, base, result, "BTC", "now", existing)
        self.assertEqual(len(rows), 9)
        for r in rows:
            self.assertEqual(r["band"], 0.01)
            self.assertAlmostEqual(sum(r["probs"]), 1.0)
        comb = [r for r in rows if r["model"] == c.MODELS["combined"]][0]
        self.assertAlmostEqual(comb["probs"][2], rows[0]["probs"][2])


    def _result(self, chronos=True, timesfm=True):
        q = [x / 100 for x in range(-4, 5)]
        errors = {}
        if not chronos:
            errors["chronos"] = "RuntimeError: boom"
        if not timesfm:
            errors["timesfm"] = "RuntimeError: boom"
        return {"model_versions": {"v": 1}, "component_errors": errors, "outputs": [
            {"horizon": h, "chronos_log_return_quantiles": q if chronos else None,
             "timesfm_log_return_quantiles": q if timesfm else None}
            for h in ("1h", "4h", "24h")]}

    def _models(self, result):
        self.write_baselines(ORIGIN)
        _, base, existing = c.plan(self.root, "BTC")
        return sorted({r["model"] for r in c.records(ORIGIN, base, result, "BTC", "now", existing)})

    def test_combined_is_marked_experimental(self):
        self.write_baselines(ORIGIN)
        _, base, existing = c.plan(self.root, "BTC")
        rows = c.records(ORIGIN, base, self._result(), "BTC", "now", existing)
        for r in rows:
            self.assertEqual(r.get("experimental", False), r["model"] == c.MODELS["combined"])

    def test_chronos_failure_keeps_timesfm(self):
        r = self._result(chronos=False)
        self.assertEqual(self._models(r), [c.MODELS["timesfm"]])
        ev = c.failure_events(r, lambda m, why: {"models": m, "reason": why})
        self.assertEqual(ev, [{"models": [c.MODELS["chronos"], c.MODELS["combined"]], "reason": "RuntimeError: boom"}])

    def test_timesfm_failure_keeps_chronos(self):
        r = self._result(timesfm=False)
        self.assertEqual(self._models(r), [c.MODELS["chronos"]])
        ev = c.failure_events(r, lambda m, why: m)
        self.assertEqual(ev, [[c.MODELS["timesfm"], c.MODELS["combined"]]])

    def test_both_fail_writes_nothing_and_two_events(self):
        r = self._result(chronos=False, timesfm=False)
        self.assertEqual(self._models(r), [])
        self.assertEqual(len(c.failure_events(r, lambda m, why: m)), 2)

    def test_no_errors_no_events(self):
        self.assertEqual(c.failure_events(self._result(), lambda m, why: m), [])


if __name__ == "__main__":
    unittest.main()
