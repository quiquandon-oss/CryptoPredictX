"""Contract tests for QUI-75 offline collect.yml Foufi wiring and disposable rehearsal."""

from __future__ import annotations

import pathlib
import sys
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

import foufi_runbook_rehearsal as rehearsal  # noqa: E402


class TestFoufiOfflineWiring(unittest.TestCase):
    def test_collect_workflow_keeps_schedule_and_disabled_foufi_gate(self) -> None:
        text = (ROOT / ".github" / "workflows" / "collect.yml").read_text(encoding="utf-8")
        # Schedule must remain unchanged (:07/:37).
        self.assertIn('cron: "7,37 * * * *"', text)
        # Foufi step must be hard-disabled by default and non-fatal.
        self.assertIn("vars.FOUFI_ENABLED == 'true'", text)
        self.assertIn("Foufi metadata shadow collector (disabled by default)", text)
        self.assertIn("FOUFI_ENABLED: ${{ vars.FOUFI_ENABLED || 'false' }}", text)
        # Only publish job may hold contents: write (ignore comment lines).
        non_comment = "\n".join(
            line for line in text.splitlines() if not line.lstrip().startswith("#")
        )
        self.assertEqual(non_comment.count("contents: write"), 1)
        # Foufi step must not receive any private write credential.
        self.assertNotIn("FOUFI_PRIVATE_TOKEN", text)

    def test_disposable_runbook_rehearsal_passes_end_to_end(self) -> None:
        result = rehearsal.run_rehearsal()
        self.assertEqual(result["status"], "PASS")
        self.assertNotEqual(result["before_sha"], result["after_sha"])
        self.assertEqual(
            result["checked_refs"], ["main", "secondary-copy", "synthetic-v1"]
        )
        self.assertEqual(result["gate_checks"]["false"], "denied")
        self.assertEqual(result["gate_checks"]["unset"], "denied")
        self.assertEqual(result["single_writer_guard"], "PASS")
        self.assertEqual(result["fsck"], "PASS")
        self.assertTrue(result["backup_deleted"])
        self.assertFalse(result["restore_reintroduced_sentinels"])
        self.assertEqual(result["sentinel_scan"], "PASS")

    def test_sentinel_scanner_fails_on_leak(self) -> None:
        with self.assertRaises(AssertionError):
            rehearsal._assert_no_sentinels({"log": f"leaked {rehearsal.TITLE_SENTINEL}"})
        with self.assertRaises(AssertionError):
            rehearsal._assert_no_sentinels({"summary": f"leaked {rehearsal.DESC_SENTINEL}"})


if __name__ == "__main__":
    unittest.main()
