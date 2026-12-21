"""Static contract tests for scripts/gen_context_api_fixtures.mjs (QUI-71)."""
from __future__ import annotations

import os
import re
import unittest

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
SCRIPT_PATH = os.path.join(ROOT, "scripts", "gen_context_api_fixtures.mjs")


class GenContextApiFixturesContractTests(unittest.TestCase):
    def setUp(self) -> None:
        with open(SCRIPT_PATH, encoding="utf-8") as f:
            raw = f.read()
        # Strip full-line // comments so only active code is inspected.
        self.code = "\n".join(line for line in raw.splitlines() if not line.lstrip().startswith("//"))

    def test_no_active_fred_routes_or_keys(self) -> None:
        for needle in (
            "/v1/context/fred/",
            "fred_dgs10",
            "fred_dgs2",
            "FRED_API_KEY",
            "fred-key-not-real",
            "DGS10",
            "DGS2",
            "NASDAQCOM",
            "SP500",
        ):
            self.assertNotIn(needle, self.code, f"unexpected active FRED reference: {needle}")
        # Only the explicit guard may mention "/fred/" or "stlouisfed.org" in active code.
        for match in re.finditer(r"(/fred/|stlouisfed\.org)", self.code, flags=re.IGNORECASE):
            line_start = self.code.rfind("\n", 0, match.start()) + 1
            line_end = self.code.find("\n", match.end())
            line = self.code[line_start : line_end if line_end != -1 else len(self.code)]
            self.assertIn("lower.includes(", line, f"unexpected active FRED reference on line: {line}")

    def test_fail_closed_guard_present(self) -> None:
        self.assertIn("function assertNonFred(", self.code)
        self.assertIn('assertNonFred(u, "upstream URL")', self.code)
        self.assertIn("assertNonFred(path,", self.code)


if __name__ == "__main__":
    unittest.main()
