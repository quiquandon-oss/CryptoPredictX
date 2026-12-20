from pathlib import Path
import unittest


PAGE = Path(__file__).resolve().parents[1] / "site" / "index.html"


class DashboardContractTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.html = PAGE.read_text(encoding="utf-8")

    def test_e1_is_visible_as_a_separate_model(self):
        self.assertIn('"E1-etf-flow":"ETF flows · E1"', self.html)
        self.assertIn('"E1-etf-flow"];', self.html)
        self.assertNotIn('"C3-chronos+timesfm-equal"', self.html)

    def test_expired_or_missing_target_time_is_not_eligible(self):
        self.assertIn('typeof f.target_utc==="string"', self.html)
        self.assertIn('Number.isFinite(Date.parse(f.target_utc))', self.html)
        self.assertIn('Date.parse(f.target_utc)>Date.now()', self.html)


if __name__ == "__main__":
    unittest.main()
