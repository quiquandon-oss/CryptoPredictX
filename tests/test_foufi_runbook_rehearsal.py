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
        # Foufi step in collect must be hard-disabled by default and non-fatal.
        self.assertIn("vars.FOUFI_ENABLED == 'true'", text)
        self.assertIn("Foufi metadata shadow collector (disabled by default)", text)
        self.assertIn("FOUFI_ENABLED: ${{ vars.FOUFI_ENABLED || 'false' }}", text)
        # Only publish job may hold contents: write (ignore comment lines).
        non_comment = "\n".join(
            line for line in text.splitlines() if not line.lstrip().startswith("#")
        )
        self.assertEqual(non_comment.count("contents: write"), 1)
        # Secret isolation: FOUFI_PRIVATE_REPO_TOKEN must ONLY appear inside foufi-publish job.
        self.assertNotIn("FOUFI_PRIVATE_TOKEN", text)
        marker = "\n  foufi-publish:\n"
        self.assertIn(marker, non_comment)
        before_foufi_pub, foufi_pub_block = non_comment.split(marker, 1)
        self.assertNotIn("FOUFI_PRIVATE_REPO_TOKEN", before_foufi_pub)
        self.assertIn("secrets.FOUFI_PRIVATE_REPO_TOKEN", foufi_pub_block)
        self.assertIn("if: ${{ vars.FOUFI_ENABLED == 'true' }}", foufi_pub_block)
        self.assertIn("contents: read", foufi_pub_block)
        self.assertNotIn("contents: write", foufi_pub_block)
        self.assertIn("group: foufi-private-publish", foufi_pub_block)
        self.assertIn("cancel-in-progress: false", foufi_pub_block)
        self.assertIn("::add-mask::$FOUFI_PRIVATE_REPO_TOKEN", foufi_pub_block)
        # Existing ETF token must remain untouched in collect and absent from foufi-publish.
        self.assertIn("secrets.RESEARCH_READ_TOKEN", before_foufi_pub)
        self.assertNotIn("RESEARCH_READ_TOKEN", foufi_pub_block)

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
