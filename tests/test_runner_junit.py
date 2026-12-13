"""Tests for scripts/ci/runner-junit.py (runner_db JUnit report)."""
from __future__ import annotations

import subprocess
import sys
import tempfile
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "ci" / "runner-junit.py"


def run(logs: dict[str, str | None]) -> ET.Element:
    with tempfile.TemporaryDirectory() as tmp:
        tmp_path = Path(tmp)
        paths = []
        for name, text in logs.items():
            path = tmp_path / name
            if text is not None:
                path.write_text(text)
            paths.append(str(path))
        out = tmp_path / "out" / "junit.xml"
        subprocess.run([sys.executable, str(SCRIPT), str(out), *paths], check=True,
                       capture_output=True)
        return ET.parse(out).getroot()


class RunnerJunitTest(unittest.TestCase):
    def test_success_logs(self) -> None:
        root = run({
            "sql.log": "psql:t.sql:9: NOTICE:  PASS: reader sees rows\nNOTICE:  PASS: writer denied\n",
            "cargo.log": "     Running tests/pg.rs (target/debug/deps/pg-1)\n"
                         "test tick_end_to_end_as_writer ... ok\n"
                         "test slow_case ... ignored\n",
        })
        self.assertEqual(root.get("tests"), "4")
        self.assertEqual(root.get("failures"), "0")
        self.assertEqual(root.get("errors"), "0")
        self.assertEqual(root.get("skipped"), "1")

    def test_sql_error_is_failure(self) -> None:
        root = run({"sql.log": "NOTICE:  PASS: one\n"
                               "psql:tests/sql/test_security.sql:31: ERROR:  FAIL: reader sees no rows\n"})
        self.assertEqual(root.get("failures"), "1")
        names = [c.get("name") for c in root.iter("testcase")]
        self.assertIn("ERROR: FAIL: reader sees no rows", names)

    def test_psql_connection_error_is_failure(self) -> None:
        root = run({"sql.log": "psql: error: connection to server failed\n"})
        self.assertEqual(root.get("failures"), "1")

    def test_cargo_failed_and_compile_error(self) -> None:
        root = run({
            "cargo.log": "test a ... FAILED\nerror[E0425]: cannot find value `x`\n",
        })
        self.assertEqual(root.get("failures"), "2")

    def test_missing_and_empty_logs_are_errors(self) -> None:
        root = run({"missing.log": None, "empty.log": ""})
        self.assertEqual(root.get("errors"), "2")

    def test_log_without_results_is_error(self) -> None:
        root = run({"noise.log": "CREATE TABLE\nDO\n"})
        self.assertEqual(root.get("errors"), "1")

    def test_pass_notice_that_quotes_error_is_not_failure(self) -> None:
        root = run({"sql.log": "psql:t.sql:4: NOTICE:  PASS: insert denied (ERROR: permission denied)\n"})
        self.assertEqual(root.get("failures"), "0")
        self.assertEqual(root.get("tests"), "1")

    def test_repeated_pass_is_kept(self) -> None:
        root = run({"sql.log": "NOTICE:  PASS: same\nNOTICE:  PASS: same\n"})
        self.assertEqual(root.get("tests"), "2")


if __name__ == "__main__":
    unittest.main()
