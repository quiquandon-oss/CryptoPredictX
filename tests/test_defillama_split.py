"""Tests for QUI-63 DeFiLlama public/private split boundary in ledger_integrity.py and collect.yml."""

from __future__ import annotations

import gzip
import hashlib
import json
import pathlib
import subprocess
import sys
import tempfile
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
        good = json.dumps(
            {
                "source": "defillama-stablecoins",
                "retrieved_at_utc": "2026-12-21T00:07:00Z",
                "validation_status": "ok",
                "raw_sha256": {"chains": "0" * 64, "assets": "1" * 64},
                "rejected_count": 0,
            }
        )
        # Note: top-level or nested key named "assets" is rejected; use explicit *_sha256 keys.
        good_clean = json.dumps(
            {
                "source": "defillama-stablecoins",
                "retrieved_at_utc": "2026-12-21T00:07:00Z",
                "validation_status": "ok",
                "chains_raw_sha256": "0" * 64,
                "assets_raw_sha256": "1" * 64,
                "normalized_sha256": "2" * 64,
                "rejected_count": 0,
            }
        )
        _write(
            self.repo,
            "context/defillama-stablecoins/metadata/2026-12.jsonl",
            (good_clean + "\n").encode("utf-8"),
        )
        _git(self.repo, "add", "-A")
        result = li.validate_changes(str(self.repo), base=self.base, orphan=False)
        self.assertEqual(result["files_checked"], 1)
        _git(self.repo, "reset", "-q", "--hard", self.base)

        for bad_line in (good, '{"source":"defillama-stablecoins","peggedAssets":[]}', '{"source":"defillama-stablecoins","nested":{"raw":{}}}'):
            with self.subTest(bad_line=bad_line):
                _write(
                    self.repo,
                    "context/defillama-stablecoins/metadata/2026-12.jsonl",
                    (bad_line + "\n").encode("utf-8"),
                )
                _git(self.repo, "add", "-A")
                with self.assertRaisesRegex(li.IntegrityError, "forbidden DeFiLlama"):
                    li.validate_changes(str(self.repo), base=self.base, orphan=False)
                _git(self.repo, "reset", "-q", "--hard", self.base)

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


if __name__ == "__main__":
    unittest.main()
