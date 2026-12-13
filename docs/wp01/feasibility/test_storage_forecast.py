#!/usr/bin/env python3
"""Tests for storage_forecast.py (ChatGPT review 45bb5907, item B)."""
import unittest
import storage_forecast as sf


class PostBackfillCapacity(unittest.TestCase):
    def test_backfill_reduces_capacity(self):
        m_in, used_in, _ = sf.months_to_limit(sf.WORKLOADS["W5"], True)
        m_out, used_out, _ = sf.months_to_limit(sf.WORKLOADS["W5"], False)
        self.assertGreater(used_in, used_out)
        self.assertLess(m_in, m_out)

    def test_capacity_formula(self):
        a = sf.WORKLOADS["W5"]
        growth = len(a) * sum(sf.live_mb_per_asset_year())
        free = sf.FREE_DB_MB - sf.SYSTEM_RESERVE_MB - sf.backfill_mb(a)
        self.assertAlmostEqual(sf.months_to_limit(a, True)[0], max(0.0, free / growth * 12))

    def test_never_negative(self):
        old = sf.FREE_DB_MB
        try:
            sf.FREE_DB_MB = 10
            self.assertEqual(sf.months_to_limit(sf.WORKLOADS["W5"], True)[0], 0.0)
        finally:
            sf.FREE_DB_MB = old

    def test_scope_is_five_assets(self):
        self.assertEqual(sorted(sf.WORKLOADS["W5"]), ["BTC", "ETH", "HYPE", "LINK", "SOL"])
        self.assertNotIn("W15", sf.WORKLOADS)


if __name__ == "__main__":
    unittest.main()
