from html.parser import HTMLParser
from pathlib import Path
import unittest


class SiteContractParser(HTMLParser):
    def __init__(self):
        super().__init__()
        self.ids = set()
        self.info_targets = []
        self.info_panels = set()
        self.views = set()
        self.nav_views = set()

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if "id" in attrs:
            self.ids.add(attrs["id"])
        if "data-info" in attrs:
            self.info_targets.append(attrs["data-info"])
        if "info-panel" in attrs.get("class", "").split():
            self.info_panels.add(attrs.get("id"))
        if "view" in attrs.get("class", "").split() and attrs.get("id", "").startswith("view-"):
            self.views.add(attrs["id"].removeprefix("view-"))
        if "data-view" in attrs:
            self.nav_views.add(attrs["data-view"])


class SiteContractTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.html = (Path(__file__).resolve().parents[1] / "site" / "index.html").read_text()
        cls.parser = SiteContractParser()
        cls.parser.feed(cls.html)

    def test_mobile_navigation_and_four_views_exist(self):
        expected = {"overview", "forecasts", "evidence", "system"}
        self.assertTrue('name="viewport"' in self.html)
        self.assertEqual(self.parser.views, expected)
        self.assertEqual(self.parser.nav_views, expected)
        self.assertIn("@media(max-width:720px)", self.html)
        self.assertIn(".mobile-nav{display:grid", self.html)

    def test_every_information_button_has_a_collapsed_panel(self):
        self.assertTrue(self.parser.info_targets)
        self.assertTrue(all(target in self.parser.ids for target in self.parser.info_targets))
        self.assertTrue(set(self.parser.info_targets).issubset(self.parser.info_panels))
        self.assertIn(".info-panel{display:none", self.html)
        self.assertIn(".info-panel.open{display:block}", self.html)
        self.assertIn('aria-expanded="false"', self.html)

    def test_only_approved_independent_models_are_displayed(self):
        self.assertIn('"C1-chronos3-tiny":"Chronos"', self.html)
        self.assertIn('"C2-timesfm2.5":"TimesFM 2.5"', self.html)
        self.assertNotIn("C3-chronos+timesfm-equal", self.html)
        self.assertIn("NO_PREDICTION", self.html)

    def test_page_reads_only_the_public_ledger_summary(self):
        self.assertIn("raw.githubusercontent.com/quiquandon-oss/CryptoPredictX/ledger/summary.json", self.html)
        self.assertNotIn("api.openai.com", self.html)
        self.assertNotIn("api.anthropic.com", self.html)
        self.assertNotIn("cloudflareworkers.com", self.html)


if __name__ == "__main__":
    unittest.main()
