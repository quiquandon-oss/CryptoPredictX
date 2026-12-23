"""Contract tests for QUI-75 offline collect.yml Foufi wiring and disposable rehearsal."""

from __future__ import annotations

import json
import os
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
    def _require_foufi_bin(self) -> pathlib.Path:
        binary = _find_foufi_bin()
        if binary is None:
            if os.environ.get("CI"):
                self.fail("cpx-foufi-shadow binary must be built in CI")
            self.skipTest("cpx-foufi-shadow binary not built in this environment")
        return binary

    def test_collect_workflow_keeps_schedule_and_disabled_foufi_gate(self) -> None:
        text = (ROOT / ".github" / "workflows" / "collect.yml").read_text(encoding="utf-8")
        # Schedule must remain unchanged (:07/:37).
        self.assertIn('cron: "7,37 * * * *"', text)
        non_comment = "\n".join(
            line for line in text.splitlines() if not line.lstrip().startswith("#")
        )
        # Only publish job may hold contents: write.
        self.assertEqual(non_comment.count("contents: write"), 1)
        # No upload-artifact step anywhere may contain foufi-private (Claude BLOCK fix).
        self.assertNotIn("name: foufi-private", non_comment)
        self.assertNotIn("path: foufi-private", non_comment)
        # No foufi-private reference may appear in any upload-artifact block.
        parts = non_comment.split("actions/upload-artifact@")
        for chunk in parts[1:]:
            block = chunk.split("\n      - ", 1)[0]
            self.assertNotIn("foufi-private", block)

        # Split sections.
        collect_block, rest = non_comment.split("\n  publish:\n", 1)
        publish_block, after_publish = rest.split("\n  verify:\n", 1)
        marker = "\n  foufi-publish:\n"
        self.assertIn(marker, after_publish)
        verify_block, foufi_pub_block = after_publish.split(marker, 1)

        # verify must not be skipped when foufi-publish is skipped (FOUFI_ENABLED unset).
        self.assertIn(
            "if: ${{ !cancelled() && needs.publish.result == 'success' && needs.publish.outputs.pushed_sha != '' }}",
            verify_block,
        )

        # collect must not run Foufi or reference FOUFI_PRIVATE_REPO_TOKEN.
        self.assertNotIn("cpx-foufi-shadow", collect_block)
        self.assertNotIn("FOUFI_PRIVATE_REPO_TOKEN", collect_block)
        self.assertIn("secrets.RESEARCH_READ_TOKEN", collect_block)

        # publish keeps BTC non-blocked, accepts BTC OR Foufi-only changes, and stages foufi-public before integrity check.
        self.assertIn("needs: [collect, foufi-publish, defillama-private-publish]", publish_block)
        self.assertIn(
            "if: ${{ !cancelled() && needs.collect.result == 'success' && (needs.collect.outputs.has_changes == 'true' || (vars.FOUFI_ENABLED == 'true' && needs.foufi-publish.outputs.has_public == 'true') || needs.defillama-private-publish.outputs.has_public == 'true' || (vars.DEFILLAMA_PRIVATE_ENABLED == 'true' && vars.DEFILLAMA_PRIVATE_PUSH_ENABLED == 'true' && !contains(fromJSON('[\"success\",\"skipped\"]'), needs.defillama-private-publish.result))) }}",
            publish_block,
        )
        self.assertIn("if: needs.collect.outputs.has_changes == 'true'", publish_block)
        self.assertIn("id: prepare_ledger", publish_block)
        self.assertIn("HAS_BTC_CHANGES: ${{ needs.collect.outputs.has_changes }}", publish_block)
        self.assertIn("LEDGER_BASE_SHA: ${{ steps.prepare_ledger.outputs.base_sha }}", publish_block)
        self.assertIn("name: foufi-public", publish_block)
        self.assertIn("id: foufi_dl", publish_block)
        self.assertIn("id: foufi_stage", publish_block)
        self.assertIn("foufi_stage_status: ${{ steps.foufi_stage_status.outputs.status }}", publish_block)
        self.assertIn("Record Foufi public staging status", publish_block)
        self.assertIn("GITHUB_STEP_SUMMARY", publish_block)
        self.assertIn("Foufi public staging: failed", publish_block)
        self.assertIn("ledger", publish_block)
        self.assertIn("context", publish_block)
        self.assertLess(
            publish_block.index("Stage Foufi public metadata into ledger"),
            publish_block.index("Record Foufi public staging status"),
        )
        self.assertLess(
            publish_block.index("Record Foufi public staging status"),
            publish_block.index("scripts/ledger_integrity.py"),
        )
        self.assertNotIn("FOUFI_PRIVATE_REPO_TOKEN", publish_block)

        # foufi-publish is isolated, read-only, gated, and references the token exactly once.
        self.assertNotIn("FOUFI_PRIVATE_TOKEN", text)
        self.assertEqual(foufi_pub_block.count("secrets.FOUFI_PRIVATE_REPO_TOKEN"), 1)
        self.assertIn("vars.FOUFI_ENABLED == 'true'", foufi_pub_block)
        self.assertIn("FOUFI_PRIVATE_PUSH_ENABLED", foufi_pub_block)
        self.assertIn("CryptoPredictX-foufi-private.git", foufi_pub_block)
        self.assertIn("cpx-foufi-shadow", foufi_pub_block)
        self.assertIn("GITHUB_STEP_SUMMARY", foufi_pub_block)
        self.assertIn("name: foufi-public", foufi_pub_block)
        self.assertIn("contents: read", foufi_pub_block)
        self.assertNotIn("contents: write", foufi_pub_block)
        self.assertIn("group: foufi-private-publish", foufi_pub_block)
        self.assertIn("cancel-in-progress: false", foufi_pub_block)
        self.assertIn("::add-mask::$FOUFI_PRIVATE_REPO_TOKEN", foufi_pub_block)
        self.assertNotIn("RESEARCH_READ_TOKEN", foufi_pub_block)

    def test_cpx_foufi_shadow_cli_split_idempotency_versioning_and_staging(self) -> None:
        binary = self._require_foufi_bin()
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

            first_pub_lines = pub_files[0].read_text(encoding="utf-8").splitlines()
            pub_rec = json.loads(first_pub_lines[0])
            priv_rec = json.loads(priv_files[0].read_text(encoding="utf-8").splitlines()[0])
            self.assertNotIn("title", pub_rec)
            self.assertNotIn("description", pub_rec)
            self.assertIn("title", priv_rec)
            self.assertIn("description", priv_rec)
            self.assertNotIn(priv_rec["title"], ok_run.stdout + ok_run.stderr)

            # 2. Identical re-run with --existing-public -> idempotent (0 new entries).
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

            # 3. Changed content -> old version retained, new version appended once.
            changed_xml = root / "changed.xml"
            orig_text = fixture.read_text(encoding="utf-8")
            # Replace first entry's title text so content_sha256 changes for that video_id only.
            entry_pos = orig_text.index("<entry>")
            marker_open, marker_close = "<title>", "</title>"
            t_start = orig_text.index(marker_open, entry_pos) + len(marker_open)
            t_end = orig_text.index(marker_close, t_start)
            old_title = orig_text[t_start:t_end]
            changed_text = orig_text[:t_start] + old_title + " — mise a jour" + orig_text[t_end:]
            changed_xml.write_text(changed_text, encoding="utf-8")
            chg_run = subprocess.run(
                [
                    str(binary),
                    "--input", str(changed_xml),
                    "--public-out", str(pub_dir),
                    "--private-out", str(priv_dir),
                    "--existing-public", str(pub_dir),
                    "--wall-start-utc", "2026-12-21T02:00:00Z",
                    "--wall-after-utc", "2026-12-21T02:00:01Z",
                    "--elapsed-secs", "0.5",
                ],
                text=True,
                capture_output=True,
                check=False,
            )
            self.assertEqual(chg_run.returncode, 0, chg_run.stderr)
            self.assertIn("entries_new=1", chg_run.stdout)
            after_lines = pub_files[0].read_text(encoding="utf-8").splitlines()
            self.assertEqual(len(after_lines), len(first_pub_lines) + 1)
            # Every previous record line must remain verbatim (append-only).
            self.assertEqual(after_lines[: len(first_pub_lines)], first_pub_lines)
            new_rec = json.loads(after_lines[-1])
            self.assertNotIn("title", new_rec)
            self.assertNotIn("description", new_rec)
            self.assertNotIn(new_rec["content_sha256"], {json.loads(l)["content_sha256"] for l in first_pub_lines})

            # 4. Stage public metadata into ledger/context/foufi and reject poisoned records.
            staged_dst = root / "ledger" / "context" / "foufi"
            staged_dst.mkdir(parents=True, exist_ok=True)
            forbidden = {"title", "description", "raw", "raw_xml", "content"}
            for src_file in sorted((pub_dir / "foufi").glob("*.jsonl")):
                lines = [l for l in src_file.read_text(encoding="utf-8").splitlines() if l.strip()]
                for l in lines:
                    rec = json.loads(l)
                    self.assertTrue(forbidden.isdisjoint(rec.keys()))
                (staged_dst / src_file.name).write_text("\n".join(lines) + "\n", encoding="utf-8")
            staged_files = sorted(staged_dst.glob("*.jsonl"))
            self.assertEqual(len(staged_files), len(pub_files))
            self.assertEqual(
                len(staged_files[0].read_text(encoding="utf-8").splitlines()),
                len(after_lines),
            )

            # 5. Malformed XML with embedded sentinel -> non-zero exit, safe error code, zero writes.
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

    def test_private_push_gate_controls_has_public(self) -> None:
        text = (ROOT / ".github" / "workflows" / "collect.yml").read_text(encoding="utf-8")
        foufi_text = text.split("\n  foufi-publish:\n", 1)[1]
        start_marker = "            if git diff --cached --quiet; then\n"
        end_marker = "\n          else\n            echo \"has_public=false\""
        self.assertIn(start_marker, foufi_text)
        snippet = foufi_text.split(start_marker, 1)[1].split(end_marker, 1)[0]
        script = "set -euo pipefail\n" + "\n".join(
            line[12:] if line.startswith("            ") else line
            for line in (start_marker + snippet).splitlines()
        ) + "\n"

        def _make_repo(tmp: pathlib.Path, reject_push: bool) -> tuple[pathlib.Path, pathlib.Path]:
            bare = tmp / "remote.git"
            work = tmp / "work"
            subprocess.run(["git", "init", "--bare", "-b", "main", str(bare)], check=True, capture_output=True)
            subprocess.run(["git", "clone", str(bare), str(work)], check=True, capture_output=True)
            subprocess.run(["git", "-C", str(work), "config", "user.name", "Test"], check=True)
            subprocess.run(["git", "-C", str(work), "config", "user.email", "t@example.invalid"], check=True)
            (work / "README.md").write_text("seed\n", encoding="utf-8")
            subprocess.run(["git", "-C", str(work), "add", "README.md"], check=True)
            subprocess.run(["git", "-C", str(work), "commit", "-q", "-m", "seed"], check=True)
            subprocess.run(["git", "-C", str(work), "push", "-q", "origin", "main"], check=True)
            if reject_push:
                hook = bare / "hooks" / "pre-receive"
                hook.write_text("#!/bin/sh\nexit 1\n", encoding="utf-8")
                hook.chmod(0o755)
            return bare, work

        def _run_case(push_enabled: str, stage_new: bool, reject_push: bool) -> tuple[int, str, str, bool]:
            with tempfile.TemporaryDirectory(prefix="qui75-gate-") as td:
                tmp = pathlib.Path(td)
                bare, work = _make_repo(tmp, reject_push=reject_push)
                before_sha = subprocess.check_output(
                    ["git", "-C", str(bare), "rev-parse", "main"], text=True
                ).strip()
                if stage_new:
                    (work / "foufi").mkdir(exist_ok=True)
                    (work / "foufi" / "2026-12.jsonl").write_text('{"video_id":"V1"}\n', encoding="utf-8")
                    subprocess.run(["git", "-C", str(work), "add", "foufi"], check=True)
                gh_out = tmp / "gh_out.txt"
                gh_sum = tmp / "gh_sum.txt"
                gh_out.write_text("", encoding="utf-8")
                gh_sum.write_text("", encoding="utf-8")
                env = {
                    "PATH": subprocess.check_output(["sh", "-c", "printf %s \"$PATH\""], text=True),
                    "HOME": str(tmp),
                    "FOUFI_PRIVATE_PUSH_ENABLED": push_enabled,
                    "GITHUB_OUTPUT": str(gh_out),
                    "GITHUB_STEP_SUMMARY": str(gh_sum),
                }
                proc = subprocess.run(
                    ["bash", "-c", script], cwd=str(work), env=env, text=True, capture_output=True
                )
                after_sha = subprocess.check_output(
                    ["git", "-C", str(bare), "rev-parse", "main"], text=True
                ).strip()
                return proc.returncode, gh_out.read_text(encoding="utf-8"), gh_sum.read_text(encoding="utf-8"), after_sha != before_sha

        # 1. FOUFI_PRIVATE_PUSH_ENABLED=false -> no push, has_public=false.
        rc, out, _, pushed = _run_case("false", stage_new=True, reject_push=False)
        self.assertEqual(rc, 0)
        self.assertFalse(pushed)
        self.assertIn("has_public=false", out)
        self.assertNotIn("has_public=true", out)

        # 2. Push enabled, remote rejects push -> non-zero exit, status=failed, has_public=false.
        rc, out, summary, pushed = _run_case("true", stage_new=True, reject_push=True)
        self.assertNotEqual(rc, 0)
        self.assertFalse(pushed)
        self.assertIn("has_public=false", out)
        self.assertIn("status=failed", out)
        self.assertIn("private_push_failed", summary)
        self.assertNotIn("has_public=true", out)

        # 3. Push enabled, remote accepts push -> exit 0, pushed=True, has_public=true.
        rc, out, _, pushed = _run_case("true", stage_new=True, reject_push=False)
        self.assertEqual(rc, 0)
        self.assertTrue(pushed)
        self.assertIn("has_public=true", out)

        # 4. Already durably stored (clean staged diff) -> exit 0, has_public=true.
        rc, out, _, pushed = _run_case("false", stage_new=False, reject_push=False)
        self.assertEqual(rc, 0)
        self.assertFalse(pushed)
        self.assertIn("has_public=true", out)

    def test_recovery_after_public_staging_failure_regenerates_public_without_rewriting_private(
        self,
    ) -> None:
        binary = self._require_foufi_bin()
        fixture = ROOT / "crates" / "cpx-ingest" / "tests" / "fixtures" / "foufi_atom_synthetic.xml"
        forbidden = {"title", "description", "raw", "raw_xml", "content"}

        def _assert_clean_obj(obj: object) -> None:
            if isinstance(obj, dict):
                for k, v in obj.items():
                    self.assertNotIn(k, forbidden, f"forbidden key {k!r} leaked into public output")
                    _assert_clean_obj(v)
            elif isinstance(obj, list):
                for item in obj:
                    _assert_clean_obj(item)

        def _run_shadow(
            pub_out: pathlib.Path,
            priv_out: pathlib.Path,
            existing_pub: pathlib.Path,
            wall_start: str,
            wall_after: str,
        ) -> subprocess.CompletedProcess[str]:
            return subprocess.run(
                [
                    str(binary),
                    "--input", str(fixture),
                    "--public-out", str(pub_out),
                    "--private-out", str(priv_out),
                    "--existing-public", str(existing_pub),
                    "--wall-start-utc", wall_start,
                    "--wall-after-utc", wall_after,
                    "--elapsed-secs", "0.5",
                ],
                text=True,
                capture_output=True,
                check=False,
            )

        with tempfile.TemporaryDirectory(prefix="qui75-recovery-") as td:
            root = pathlib.Path(td)
            priv_dir = root / "priv"
            ledger_context = root / "ledger-ro" / "context"
            ledger_context.mkdir(parents=True)
            pub1 = root / "pub1"
            pub2 = root / "pub2"
            pub3 = root / "pub3"

            # Run 1: fresh private store + empty public ledger -> 4 new entries written to both.
            r1 = _run_shadow(pub1, priv_dir, ledger_context, "2026-12-22T01:00:00Z", "2026-12-22T01:00:01Z")
            self.assertEqual(r1.returncode, 0, r1.stderr)
            self.assertIn("foufi_shadow: status=ok entries_new=4", r1.stdout)
            priv_files = sorted((priv_dir / "foufi").glob("*.jsonl"))
            self.assertTrue(priv_files)
            priv_snapshot_1 = {p.name: p.read_bytes() for p in priv_files}
            priv_lines_1 = [
                json.loads(line)
                for p in priv_files
                for line in p.read_text(encoding="utf-8").splitlines()
                if line.strip()
            ]
            self.assertEqual(len(priv_lines_1), 4)

            # Simulate public artifact/staging failure: ledger_context remains empty.
            # Run 2: same private store + still-empty public ledger -> regenerates all 4 public
            # records with zero forbidden keys, leaving private files byte-for-byte unchanged.
            r2 = _run_shadow(pub2, priv_dir, ledger_context, "2026-12-22T02:00:00Z", "2026-12-22T02:00:01Z")
            self.assertEqual(r2.returncode, 0, r2.stderr)
            self.assertIn("foufi_shadow: status=ok entries_new=4", r2.stdout)
            for rec in priv_lines_1:
                self.assertNotIn(rec["title"], r2.stdout + r2.stderr)
            priv_files_2 = sorted((priv_dir / "foufi").glob("*.jsonl"))
            self.assertEqual(priv_snapshot_1, {p.name: p.read_bytes() for p in priv_files_2})

            pub2_files = sorted((pub2 / "foufi").glob("*.jsonl"))
            self.assertTrue(pub2_files)
            pub2_count = 0
            for src in pub2_files:
                dst = ledger_context / "foufi" / src.name
                dst.parent.mkdir(parents=True, exist_ok=True)
                content = src.read_text(encoding="utf-8")
                for line in content.splitlines():
                    if line.strip():
                        _assert_clean_obj(json.loads(line))
                        pub2_count += 1
                dst.write_text(content, encoding="utf-8")
            self.assertEqual(pub2_count, 4)

            # Run 3: public ledger now contains the 4 records -> idempotent 0 new entries;
            # private files remain byte-for-byte unchanged.
            r3 = _run_shadow(pub3, priv_dir, ledger_context, "2026-12-22T03:00:00Z", "2026-12-22T03:00:01Z")
            self.assertEqual(r3.returncode, 0, r3.stderr)
            self.assertIn("foufi_shadow: status=ok entries_new=0", r3.stdout)
            self.assertFalse(pub3.exists())
            priv_files_3 = sorted((priv_dir / "foufi").glob("*.jsonl"))
            self.assertEqual(priv_snapshot_1, {p.name: p.read_bytes() for p in priv_files_3})


if __name__ == "__main__":
    unittest.main()
