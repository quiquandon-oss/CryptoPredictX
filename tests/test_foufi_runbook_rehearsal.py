"""Contract tests for QUI-75 offline collect.yml Foufi wiring and disposable rehearsal."""

from __future__ import annotations

import json
import pathlib
import subprocess
import sys
import tempfile
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

import foufi_runbook_rehearsal as rehearsal  # noqa: E402


def _find_foufi_bin() -> pathlib.Path | None:
    for rel in ("target/release/cpx-foufi-shadow", "target/debug/cpx-foufi-shadow"):
        cand = ROOT / rel
        if cand.exists():
            return cand
    return None


class TestFoufiOfflineWiring(unittest.TestCase):
    def test_collect_workflow_keeps_schedule_and_disabled_foufi_gate(self) -> None:
        text = (ROOT / ".github" / "workflows" / "collect.yml").read_text(encoding="utf-8")
        # Schedule must remain unchanged (:07/:37).
        self.assertIn('cron: "7,37 * * * *"', text)
        # Foufi step in collect invokes real QUI-74 CLI, is hard-disabled and non-fatal.
        self.assertIn("vars.FOUFI_ENABLED == 'true'", text)
        self.assertIn("Foufi metadata shadow collector (disabled by default)", text)
        self.assertIn("cpx-foufi-shadow", text)
        self.assertIn("GITHUB_STEP_SUMMARY", text)
        self.assertIn("name: foufi-private", text)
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
        self.assertIn("FOUFI_PRIVATE_PUSH_ENABLED", foufi_pub_block)
        self.assertIn("CryptoPredictX-foufi-private.git", foufi_pub_block)
        self.assertIn("if: ${{ vars.FOUFI_ENABLED == 'true' && needs.collect.outputs.foufi_has_private == 'true' }}", foufi_pub_block)
        self.assertIn("contents: read", foufi_pub_block)
        self.assertNotIn("contents: write", foufi_pub_block)
        self.assertIn("group: foufi-private-publish", foufi_pub_block)
        self.assertIn("cancel-in-progress: false", foufi_pub_block)
        self.assertIn("::add-mask::$FOUFI_PRIVATE_REPO_TOKEN", foufi_pub_block)
        # Existing ETF token must remain untouched in collect and absent from foufi-publish.
        self.assertIn("secrets.RESEARCH_READ_TOKEN", before_foufi_pub)
        self.assertNotIn("RESEARCH_READ_TOKEN", foufi_pub_block)

    def test_cpx_foufi_shadow_cli_split_idempotency_and_failure_isolation(self) -> None:
        binary = _find_foufi_bin()
        if binary is None:
            self.skipTest("cpx-foufi-shadow binary not built in this environment")
        fixture = ROOT / "crates" / "cpx-ingest" / "tests" / "fixtures" / "foufi_atom_synthetic.xml"
        with tempfile.TemporaryDirectory(prefix="qui75-cli-") as tmp:
            root = pathlib.Path(tmp)
            pub_dir = root / "pub"
            priv_dir = root / "priv"

            # 1. Valid synthetic fixture -> strictly separated Storage B outputs.
            ok_run = subprocess.run(
                [
                    str(binary),
                    "--input", str(fixture),
                    "--public-out", str(pub_dir),
                    "--private-out", str(priv_dir),
                    "--wall-start-utc", "2026-12-21T00:00:00Z",
                    "--wall-after-utc", "2026-12-21T00:00:01Z",
                    "--elapsed-secs", "0.5",
                ],
                text=True,
                capture_output=True,
                check=False,
            )
            self.assertEqual(ok_run.returncode, 0, ok_run.stderr)
            self.assertIn("foufi_shadow: status=ok entries_new=", ok_run.stdout)
            self.assertEqual(ok_run.stderr, "")

            pub_files = sorted((pub_dir / "foufi").glob("*.jsonl"))
            priv_files = sorted((priv_dir / "foufi").glob("*.jsonl"))
            self.assertTrue(pub_files)
            self.assertTrue(priv_files)

            pub_rec = json.loads(pub_files[0].read_text(encoding="utf-8").splitlines()[0])
            priv_rec = json.loads(priv_files[0].read_text(encoding="utf-8").splitlines()[0])
            self.assertNotIn("title", pub_rec)
            self.assertNotIn("description", pub_rec)
            self.assertIn("title", priv_rec)
            self.assertIn("description", priv_rec)
            # No private title/description text may leak into stdout or stderr.
            self.assertNotIn(priv_rec["title"], ok_run.stdout + ok_run.stderr)

            # 2. Re-run with --existing-public -> idempotent (0 new entries).
            dup_run = subprocess.run(
                [
                    str(binary),
                    "--input", str(fixture),
                    "--public-out", str(pub_dir),
                    "--private-out", str(priv_dir),
                    "--existing-public", str(pub_dir),
                    "--wall-start-utc", "2026-12-21T01:00:00Z",
                    "--wall-after-utc", "2026-12-21T01:00:01Z",
                    "--elapsed-secs", "0.5",
                ],
                text=True,
                capture_output=True,
                check=False,
            )
            self.assertEqual(dup_run.returncode, 0, dup_run.stderr)
            self.assertIn("entries_new=0", dup_run.stdout)

            # 3. Malformed XML with embedded sentinel -> non-zero exit, safe error code, zero writes.
            bad_xml = root / "bad.xml"
            bad_xml.write_text(
                f'<feed><entry><title>{rehearsal.TITLE_SENTINEL}</title></feed>',
                encoding="utf-8",
            )
            bad_pub = root / "bad_pub"
            bad_priv = root / "bad_priv"
            bad_run = subprocess.run(
                [
                    str(binary),
                    "--input", str(bad_xml),
                    "--public-out", str(bad_pub),
                    "--private-out", str(bad_priv),
                ],
                text=True,
                capture_output=True,
                check=False,
            )
            self.assertNotEqual(bad_run.returncode, 0)
            self.assertIn("foufi_shadow: status=error reason=foufi_parse_failed", bad_run.stderr)
            self.assertNotIn(rehearsal.TITLE_SENTINEL, bad_run.stdout + bad_run.stderr)
            self.assertFalse(bad_pub.exists())
            self.assertFalse(bad_priv.exists())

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
