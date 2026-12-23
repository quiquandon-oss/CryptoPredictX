"""Tests for QUI-63 DeFiLlama public/private split boundary in ledger_integrity.py and collect.yml."""

from __future__ import annotations

import gzip
import hashlib
import json
import os
import pathlib
import subprocess
import sys
import tempfile
import textwrap
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

import ledger_integrity as li  # noqa: E402


def _git(cwd: pathlib.Path, *args: str) -> str:
    return subprocess.run(
        ["git", *args],
        cwd=str(cwd),
        text=True,
        capture_output=True,
        check=True,
    ).stdout.strip()


def _write(repo: pathlib.Path, rel: str, content: bytes) -> None:
    target = repo / rel
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(content)


class TestDefillamaPublicPrivateSplit(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory(prefix="qui63-split-")
        self.repo = pathlib.Path(self._tmp.name)
        _git(self.repo, "init", "-b", "ledger")
        _git(self.repo, "config", "user.name", "Test")
        _git(self.repo, "config", "user.email", "test@example.invalid")
        _write(self.repo, "README.md", b"# test\n")
        _git(self.repo, "add", "-A")
        _git(self.repo, "commit", "-q", "-m", "base")
        self.base = _git(self.repo, "rev-parse", "HEAD")

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def test_rejects_defillama_raw_and_full_normalized_in_public_bundle(self) -> None:
        raw = json.dumps({"peggedAssets": []}).encode("utf-8")
        sha = hashlib.sha256(raw).hexdigest()
        _write(
            self.repo,
            f"context/defillama-stablecoins/raw/{sha}.json.gz",
            gzip.compress(raw),
        )
        _git(self.repo, "add", "-A")
        with self.assertRaisesRegex(li.IntegrityError, "QUI-63 forbids"):
            li.validate_changes(str(self.repo), base=self.base, orphan=False)
        _git(self.repo, "reset", "-q", "--hard", self.base)

        _write(
            self.repo,
            "context/defillama-stablecoins/2026-12.jsonl",
            b'{"retrieved_at_utc":"2026-12-21T00:00:00Z","assets":[]}\n',
        )
        _git(self.repo, "add", "-A")
        with self.assertRaisesRegex(li.IntegrityError, "QUI-63 forbids"):
            li.validate_changes(str(self.repo), base=self.base, orphan=False)

    def test_accepts_metadata_only_and_rejects_forbidden_keys(self) -> None:
        base_rec = {
            "schema_version": 1,
            "source": "defillama-stablecoins",
            "date": "2026-12-21",
            "retrieved_at": "2026-12-21T00:07:00Z",
            "endpoints": [
                "https://stablecoins.llama.fi/stablecoins?includePrices=true",
                "https://stablecoins.llama.fi/stablecoinchains",
            ],
            "assets_raw_sha256": "1" * 64,
            "chains_raw_sha256": "0" * 64,
            "normalized_sha256": "2" * 64,
            "validation": {
                "status": "OK",
                "asset_count": 3,
                "chain_count": 3,
                "rejected_count": 0,
            },
            "rejected_count": 0,
        }
        _write(
            self.repo,
            "context/defillama-stablecoins/metadata/2026-12.jsonl",
            (json.dumps(base_rec) + "\n").encode("utf-8"),
        )
        _git(self.repo, "add", "-A")
        result = li.validate_changes(str(self.repo), base=self.base, orphan=False)
        self.assertEqual(result["files_checked"], 1)
        _git(self.repo, "reset", "-q", "--hard", self.base)

        def _mut(fn):
            copy = json.loads(json.dumps(base_rec))
            fn(copy)
            return json.dumps(copy)

        bad_cases = [
            ("unknown_top_payload", _mut(lambda r: r.update({"payload": {"chain_circulating": {}}}))),
            ("unknown_top_data", _mut(lambda r: r.update({"data": [{"id": "1"}]}))),
            ("unknown_top_rows", _mut(lambda r: r.update({"rows": []}))),
            ("unknown_top_note", _mut(lambda r: r.update({"note": "x" * 200}))),
            ("unknown_nested_validation", _mut(lambda r: r["validation"].update({"assets": 3}))),
            ("bad_endpoints", _mut(lambda r: r.update({"endpoints": ["https://evil.invalid/x"]}))),
            ("bad_schema_bool", _mut(lambda r: r.update({"schema_version": True}))),
            ("bad_sha_short", _mut(lambda r: r.update({"normalized_sha256": "abcd"}))),
            ("bad_count_type", _mut(lambda r: r["validation"].update({"asset_count": "3"}))),
            ("bad_count_bool", _mut(lambda r: r["validation"].update({"chain_count": True}))),
            ("bad_status", _mut(lambda r: r["validation"].update({"status": "RAW"}))),
            ("mismatched_rejected", _mut(lambda r: r.update({"rejected_count": 1}))),
            ("missing_key", _mut(lambda r: r.pop("normalized_sha256"))),
            ("oversized_line", _mut(lambda r: r.update({"note": "a" * 1200}))),
        ]
        for label, bad_line in bad_cases:
            with self.subTest(case=label):
                _write(
                    self.repo,
                    "context/defillama-stablecoins/metadata/2026-12.jsonl",
                    (bad_line + "\n").encode("utf-8"),
                )
                _git(self.repo, "add", "-A")
                with self.assertRaises(li.IntegrityError):
                    li.validate_changes(str(self.repo), base=self.base, orphan=False)
                _git(self.repo, "reset", "-q", "--hard", self.base)

    def test_run_status_records_hold_time_and_result_only(self) -> None:
        path = "context/defillama-stablecoins/status/2026-12.jsonl"
        good = '{"at":"2026-12-23T19:07:00Z","status":"ok"}\n'
        _write(self.repo, path, good.encode())
        _git(self.repo, "add", "-A")
        self.assertEqual(li.validate_changes(str(self.repo), base=self.base, orphan=False)["files_checked"], 1)
        _git(self.repo, "commit", "-q", "-m", "status")
        base = _git(self.repo, "rev-parse", "HEAD")
        fail = good.replace("ok", "failed")
        cases = [
            (path, good + fail, True),
            (path, fail, False),  # rewrites history
            (path, good + '{"at":"2026-12-23T19:37:00Z","status":"error 500"}\n', False),
            (path, good + '{"at":"2026-12-23T19:37:00Z","status":["ok"]}\n', False),
            (path, good + '{"at":"today","status":"ok"}\n', False),
            (path, good + '{"at":"2026-12-23T19:37:00Z","status":"failed","error":"x"}\n', False),
            (path, good + '{"at":"2026-12-23T19:37:00Z"}\n', False),
            ("context/defillama-stablecoins/status/other.jsonl", good, False),
        ]
        for rel, content, accepted in cases:
            with self.subTest(content=content, rel=rel):
                _write(self.repo, rel, content.encode())
                _git(self.repo, "add", "-A")
                if accepted:
                    li.validate_changes(str(self.repo), base=base, orphan=False)
                else:
                    with self.assertRaises(li.IntegrityError):
                        li.validate_changes(str(self.repo), base=base, orphan=False)
                _git(self.repo, "reset", "-q", "--hard", base)

    def test_collect_workflow_keeps_both_defillama_flags_disabled(self) -> None:
        text = (ROOT / ".github" / "workflows" / "collect.yml").read_text(encoding="utf-8")
        self.assertIn('cron: "7,37 * * * *"', text)
        self.assertIn("vars.CPX_CONTEXT_ENABLED == 'true'", text)
        self.assertIn("vars.DEFILLAMA_PRIVATE_ENABLED == 'true'", text)
        self.assertIn("defillama-private-publish:", text)
        self.assertIn("group: defillama-private-publish", text)
        # Artifact exposure closure (QUI-63): integrity guard must run in collect
        # after packaging and BEFORE uploading ledger-update.bundle.
        stage_pos = text.index("- name: Package ledger changes for publish job")
        pre_upload_pos = text.index("- name: Validate ledger bundle before upload (fail closed)")
        upload_pos = text.index("- name: Upload ledger bundle")
        self.assertLess(stage_pos, pre_upload_pos)
        self.assertLess(pre_upload_pos, upload_pos)


class TestDefillamaPrivateWriteJob(unittest.TestCase):
    def setUp(self) -> None:
        text = (ROOT / ".github/workflows/collect.yml").read_text(encoding="utf-8")
        self.text = text
        self.job = text[text.index("\n  defillama-private-publish:\n"):]

    def test_off_by_default_and_main_only(self) -> None:
        self.assertIn("vars.DEFILLAMA_PRIVATE_ENABLED == 'true' && github.ref == 'refs/heads/main'", self.job)
        self.assertIn('if [ "$PUSH_ENABLED" != "true" ]', self.job)
        self.assertIn("environment: defillama-private", self.job)

    def test_failure_is_visible_and_does_not_block_publish(self) -> None:
        self.assertNotIn("continue-on-error: true\n    environment", self.job)
        self.assertNotRegex(self.job, r"(?m)^\s+continue-on-error: true")
        self.assertIn('exit "$rc"', self.job)
        self.assertIn("GITHUB_STEP_SUMMARY", self.job)
        publish = self.text[self.text.index("\n  publish:\n"):self.text.index("\n  verify:\n")]
        self.assertIn("if: ${{ !cancelled() && needs.collect.result == 'success'", publish)

    def test_run_status_step(self) -> None:
        publish = self.text[self.text.index("\n  publish:\n"):self.text.index("\n  verify:\n")]
        step = publish[publish.index("- name: Record DeFiLlama run status"):publish.index("- name: Validate ledger integrity")]
        self.assertIn("vars.DEFILLAMA_PRIVATE_ENABLED == 'true' && vars.DEFILLAMA_PRIVATE_PUSH_ENABLED == 'true' && needs.defillama-private-publish.result != 'skipped'", step)
        self.assertIn("continue-on-error: true", step)
        script = textwrap.dedent(step[step.index("run: |\n") + len("run: |\n"):])
        for job, stage, expected in [
            ("success", "success", "ok"), ("success", "failure", "failed"), ("success", "skipped", "failed"),
            ("failure", "skipped", "failed"), ("cancelled", "skipped", "failed"),
        ]:
            with self.subTest(job=job, stage=stage), tempfile.TemporaryDirectory() as tmp:
                subprocess.run(["bash", "-e", "-c", script], cwd=tmp, check=True,
                               env={**os.environ, "JOB_RESULT": job, "STAGE_OUTCOME": stage})
                files = list(pathlib.Path(tmp).glob("ledger/context/defillama-stablecoins/status/*.jsonl"))
                rec = json.loads(files[0].read_text())
                self.assertEqual((set(rec), rec["status"]), ({"at", "status"}, expected))
                self.assertEqual(files[0].stem, rec["at"][:7])

    def test_missing_run_record_fails_the_run(self) -> None:
        publish = self.text[self.text.index("\n  publish:\n"):self.text.index("\n  verify:\n")]
        step = publish[publish.index("- name: Record DeFiLlama run status"):publish.index("- name: Validate ledger integrity")]
        self.assertIn("id: defillama_run_record\n", step)
        self.assertIn("defillama_run_record: ${{ steps.defillama_run_record.outcome }}", publish)
        # Every run with both switches on publishes a record, also without other new data.
        self.assertIn("vars.DEFILLAMA_PRIVATE_PUSH_ENABLED == 'true' && needs.defillama-private-publish.result != 'skipped'))", publish)
        # The status write fails: the step fails and leaves no record.
        script = textwrap.dedent(step[step.index("run: |\n") + len("run: |\n"):])
        with tempfile.TemporaryDirectory() as tmp:
            blocked = pathlib.Path(tmp) / "ledger/context/defillama-stablecoins"
            blocked.mkdir(parents=True)
            (blocked / "status").write_text("not a folder")
            done = subprocess.run(["bash", "-e", "-c", script], cwd=tmp, capture_output=True,
                                  env={**os.environ, "JOB_RESULT": "success", "STAGE_OUTCOME": "success"})
            self.assertNotEqual(done.returncode, 0)
            self.assertEqual((blocked / "status").read_text(), "not a folder")
        # The guard job then turns the run red, also when publish failed or was skipped.
        job = self.text[self.text.index("\n  defillama-run-record:\n"):self.text.index("\n  etf-alt-status:\n")]
        cond = next(line for line in job.splitlines() if line.strip().startswith("if: "))
        expr = cond[cond.index("{{") + 2:cond.rindex("}}")]
        for old, new in [("always()", "True"), ("&&", " and "), ("||", " or ")]:
            expr = expr.replace(old, new)
        def runs(result, record, on="true", push="true", ref="refs/heads/main"):
            values = {"needs.publish.outputs.defillama_run_record": record, "needs.publish.result": result,
                      "vars.DEFILLAMA_PRIVATE_ENABLED": on, "vars.DEFILLAMA_PRIVATE_PUSH_ENABLED": push, "github.ref": ref}
            text = expr
            for name, value in values.items():
                self.assertIn(name, text)
                text = text.replace(name, repr(value))
            return eval(text.strip(), {"__builtins__": {}})
        self.assertFalse(runs("success", "success"))
        for case in [("success", "failure"), ("success", "skipped"), ("failure", "success"), ("skipped", ""), ("cancelled", "")]:
            self.assertTrue(runs(*case), case)
        self.assertFalse(runs("success", "skipped", on=""))
        self.assertFalse(runs("success", "skipped", push=""))
        self.assertFalse(runs("success", "skipped", ref="refs/heads/x"))
        self.assertIn("exit 1", job)
        self.assertNotIn("continue-on-error", job)

    def test_write_token_stays_in_the_private_job(self) -> None:
        ref = "secrets.DEFILLAMA_PRIVATE_WRITE_TOKEN"
        self.assertEqual(self.text.count("${{ " + ref), 2)
        self.assertEqual(self.job.count("${{ " + ref), 2)

    def test_only_public_metadata_leaves_the_job(self) -> None:
        self.assertEqual(self.job.count("upload-artifact"), 1)
        self.assertIn("path: defillama-public/context/defillama-stablecoins/metadata\n", self.job)
        self.assertLess(self.job.index("git push -q origin HEAD"), self.job.index("upload-artifact"))


if __name__ == "__main__":
    unittest.main()
