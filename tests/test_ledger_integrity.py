"""Unit and bare-remote workflow regression tests for scripts/ledger_integrity.py (QUI-64)."""
from __future__ import annotations

import gzip
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
SCRIPTS_DIR = os.path.join(ROOT, "scripts")
WORKFLOW_PATH = os.path.join(ROOT, ".github", "workflows", "collect.yml")

sys.path.insert(0, SCRIPTS_DIR)
import ledger_integrity as li  # noqa: E402

CANDLE_HEADER = "open_time_utc,open_time_ms,open,high,low,close,volume,trades,first_seen_utc\n"
CANDLE_ROW_1 = "2026-12-01T00:00:00Z,1796083200000,100.0,101.0,99.0,100.5,10.0,5,2026-12-01T00:15:00Z\n"
CANDLE_ROW_2 = "2026-12-01T00:15:00Z,1796084100000,100.5,102.0,100.0,101.5,12.0,6,2026-12-01T00:30:00Z\n"


def _git(cwd: str, *args: str, env: dict[str, str] | None = None) -> str:
    merged_env = {
        **os.environ,
        "GIT_AUTHOR_NAME": "test",
        "GIT_AUTHOR_EMAIL": "t@example.com",
        "GIT_COMMITTER_NAME": "test",
        "GIT_COMMITTER_EMAIL": "t@example.com",
        **(env or {}),
    }
    return subprocess.run(
        ["git", "-c", "core.quotepath=off", *args],
        cwd=cwd,
        env=merged_env,
        capture_output=True,
        text=True,
        check=True,
    ).stdout


def _write_file(base: str, rel: str, content: bytes | str, mode: int = 0o644) -> str:
    full = os.path.join(base, rel)
    os.makedirs(os.path.dirname(full) or base, exist_ok=True)
    data = content.encode("utf-8") if isinstance(content, str) else content
    with open(full, "wb") as f:
        f.write(data)
    os.chmod(full, mode)
    return full


def _raw_gz_entry(payload: dict) -> tuple[str, bytes]:
    raw = json.dumps(payload, separators=(",", ":")).encode("utf-8")
    sha = hashlib.sha256(raw).hexdigest()
    gz = gzip.compress(raw)
    return f"context/defillama-stablecoins/raw/{sha}.json.gz", gz


def _extract_step_script(step_name: str) -> str:
    with open(WORKFLOW_PATH, encoding="utf-8") as f:
        text = f.read()
    marker = f"- name: {step_name}\n"
    idx = text.index(marker)
    rest = text[idx + len(marker) :]
    m = re.search(r"        run: \|\n((?:          .*\n|\n)+)", rest)
    if not m:
        raise AssertionError(f"could not extract run script for {step_name!r}")
    lines = m.group(1).splitlines()
    return "\n".join(line[10:] if line.startswith("          ") else "" for line in lines)


class LedgerIntegrityRuleTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.d = self._tmp.name
        _git(self.d, "init", "-q", "-b", "ledger")
        _write_file(self.d, "README.md", "# CryptoPredict X ledger\n")
        _write_file(self.d, "summary.json", json.dumps({"ok": True}))
        _write_file(
            self.d,
            "forecasts/BTC/2026-12.jsonl",
            json.dumps({"id": "f1"}) + "\n" + json.dumps({"id": "f2"}) + "\n",
        )
        _write_file(self.d, "candles/hyperliquid-perp/BTC/15m/2026-12.csv", CANDLE_HEADER + CANDLE_ROW_1)
        _git(self.d, "add", "-A")
        _git(self.d, "commit", "-q", "-m", "initial")
        self.base = _git(self.d, "rev-parse", "HEAD").strip()

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def _validate(self, **kwargs) -> dict[str, int]:
        return li.validate_changes(cwd=self.d, base=self.base, orphan=False, **kwargs)

    def test_valid_append_summary_csv_and_raw_archive(self) -> None:
        _write_file(
            self.d,
            "forecasts/BTC/2026-12.jsonl",
            json.dumps({"id": "f1"}) + "\n" + json.dumps({"id": "f2"}) + "\n" + json.dumps({"id": "f3"}) + "\n",
        )
        _write_file(
            self.d,
            "candles/hyperliquid-perp/BTC/15m/2026-12.csv",
            CANDLE_HEADER + CANDLE_ROW_1 + CANDLE_ROW_2,
        )
        _write_file(self.d, "summary.json", json.dumps({"ok": True, "n": 3}))
        raw_path, raw_gz = _raw_gz_entry({"assets": [{"id": "usdt"}]})
        _write_file(self.d, raw_path, raw_gz)
        _git(self.d, "add", "-A")
        stats = self._validate()
        self.assertEqual(stats["files_checked"], 4)
        self.assertGreater(stats["push_bytes"], 0)

    def test_path_allowlist_and_traversal_rejections(self) -> None:
        bad_paths = [
            ".github/workflows/pwn.yml",
            ".gitattributes",
            ".gitmodules",
            "site/index.html",
            "SITE/index.html",
            "Summary.json",
            "readme.md",
            "evil/payload.jsonl",
            "f\u043erecasts/BTC/2026-12.jsonl",  # Cyrillic 'o' lookalike
            "forecasts/.hidden/2026-12.jsonl",
        ]
        for rel in bad_paths:
            with self.subTest(path=rel):
                with self.assertRaises(li.IntegrityError):
                    li.validate_path(rel)
        for rel in ("../summary.json", "/etc/passwd", "candles/../site/x", "candles\\BTC\\a.csv", "candles/"):
            with self.subTest(path=rel):
                with self.assertRaises(li.IntegrityError):
                    li.validate_path(rel)
        _write_file(self.d, "candles/hyperliquid-perp/BTC/15m/notes.txt", "unexpected\n")
        _git(self.d, "add", "-A")
        with self.assertRaisesRegex(li.IntegrityError, "unexpected file type"):
            self._validate()

    def test_rejects_jsonl_rewrite_and_truncation(self) -> None:
        _write_file(
            self.d,
            "forecasts/BTC/2026-12.jsonl",
            json.dumps({"id": "tampered"}) + "\n" + json.dumps({"id": "f2"}) + "\n",
        )
        _git(self.d, "add", "-A")
        with self.assertRaisesRegex(li.IntegrityError, "append-only"):
            self._validate()

        _write_file(self.d, "forecasts/BTC/2026-12.jsonl", json.dumps({"id": "f1"}) + "\n")
        _git(self.d, "add", "-A")
        with self.assertRaisesRegex(li.IntegrityError, "append-only"):
            self._validate()

    def test_rejects_bad_appended_jsonl_lines(self) -> None:
        prefix = json.dumps({"id": "f1"}) + "\n" + json.dumps({"id": "f2"}) + "\n"
        for suffix in ('{"id":"f3"}', "not-json\n", "[1,2,3]\n", "\n"):
            with self.subTest(suffix=suffix):
                _write_file(self.d, "forecasts/BTC/2026-12.jsonl", prefix + suffix)
                _git(self.d, "add", "-A")
                with self.assertRaises(li.IntegrityError):
                    self._validate()

    def test_rejects_candle_csv_rewrite_and_bad_columns(self) -> None:
        _write_file(
            self.d,
            "candles/hyperliquid-perp/BTC/15m/2026-12.csv",
            CANDLE_HEADER + CANDLE_ROW_2,
        )
        _git(self.d, "add", "-A")
        with self.assertRaisesRegex(li.IntegrityError, "append-only"):
            self._validate()

        _write_file(
            self.d,
            "candles/hyperliquid-perp/BTC/15m/2026-12.csv",
            CANDLE_HEADER + CANDLE_ROW_1 + "2026-12-01T00:15:00Z,bad\n",
        )
        _git(self.d, "add", "-A")
        with self.assertRaisesRegex(li.IntegrityError, "column count"):
            self._validate()

    def test_rejects_deletion_rename_and_readme_modification(self) -> None:
        os.remove(os.path.join(self.d, "README.md"))
        _git(self.d, "add", "-A")
        with self.assertRaisesRegex(li.IntegrityError, "disallowed git status 'D'"):
            self._validate()
        _git(self.d, "reset", "-q", "--hard", self.base)

        _git(self.d, "mv", "forecasts/BTC/2026-12.jsonl", "forecasts/BTC/2026-11.jsonl")
        with self.assertRaisesRegex(li.IntegrityError, "disallowed git status 'D'"):
            self._validate()
        _git(self.d, "reset", "-q", "--hard", self.base)

        _write_file(self.d, "README.md", "# modified\n")
        _git(self.d, "add", "-A")
        with self.assertRaisesRegex(li.IntegrityError, "README.md"):
            self._validate()

    def test_rejects_executable_symlink_and_non_object_summary(self) -> None:
        _write_file(self.d, "events/run.jsonl", '{"ok":true}\n', mode=0o755)
        _git(self.d, "add", "-A")
        with self.assertRaisesRegex(li.IntegrityError, "100755"):
            self._validate()
        _git(self.d, "reset", "-q", "--hard", self.base)
        os.remove(os.path.join(self.d, "events/run.jsonl")) if os.path.exists(os.path.join(self.d, "events/run.jsonl")) else None

        link_path = os.path.join(self.d, "events/link.jsonl")
        os.makedirs(os.path.dirname(link_path), exist_ok=True)
        os.symlink("/etc/passwd", link_path)
        _git(self.d, "add", "-A")
        with self.assertRaisesRegex(li.IntegrityError, "120000"):
            self._validate()
        _git(self.d, "reset", "-q", "--hard", self.base)
        os.unlink(link_path) if os.path.lexists(link_path) else None

        _write_file(self.d, "summary.json", "[1, 2, 3]")
        _git(self.d, "add", "-A")
        with self.assertRaisesRegex(li.IntegrityError, "JSON object"):
            self._validate()

    def test_rejects_bad_raw_archive_and_raw_modification(self) -> None:
        raw_path, raw_gz = _raw_gz_entry({"assets": []})
        # Wrong digest in filename (using compressed bytes SHA-256 instead of decompressed)
        comp_sha = hashlib.sha256(raw_gz).hexdigest()
        _write_file(self.d, f"context/defillama-stablecoins/raw/{comp_sha}.json.gz", raw_gz)
        _git(self.d, "add", "-A")
        with self.assertRaisesRegex(li.IntegrityError, "decompressed SHA-256"):
            self._validate()
        _git(self.d, "reset", "-q", "--hard", self.base)

        # Valid add committed, then modification rejected
        _write_file(self.d, raw_path, raw_gz)
        _git(self.d, "add", "-A")
        _git(self.d, "commit", "-q", "-m", "add raw")
        self.base = _git(self.d, "rev-parse", "HEAD").strip()

        _write_file(self.d, raw_path, gzip.compress(b'{"assets":[1]}'))
        _git(self.d, "add", "-A")
        with self.assertRaisesRegex(li.IntegrityError, "add-only"):
            self._validate()

    def test_size_cap_boundaries(self) -> None:
        line = json.dumps({"p": "x" * 100}) + "\n"
        _write_file(self.d, "events/size.jsonl", line)
        _git(self.d, "add", "-A")
        exact = len(line.encode("utf-8"))
        self.assertEqual(
            self._validate(max_file_bytes=exact, max_push_bytes=exact)["push_bytes"],
            exact,
        )
        with self.assertRaisesRegex(li.IntegrityError, "exceeds max"):
            self._validate(max_file_bytes=exact - 1, max_push_bytes=exact)
        with self.assertRaisesRegex(li.IntegrityError, "exceeds max"):
            self._validate(max_file_bytes=exact, max_push_bytes=exact - 1)

    def test_rejects_values_cpx_verify_cannot_read(self) -> None:
        bad = {
            "overflow_pos": '{"x":1e999}',
            "overflow_neg": '{"x":-1e999}',
            "lone_surrogate": '{"x":"\\ud800"}',
            "deep_nesting": "[" * 200 + "]" * 200,
            "huge_int": '{"x":' + "9" * 400 + "}",
        }
        for name, payload in bad.items():
            with self.subTest(case=name):
                with self.assertRaises(li.IntegrityError):
                    li._strict_json_loads(payload, name)
        for ok in ('{"x":1.5e3}', '{"x":18446744073709551615}', '{"x":"\\u00e9"}'):
            with self.subTest(ok=ok):
                li._strict_json_loads(ok, "ok")

    def test_rejects_non_standard_json_constants(self) -> None:
        jsonl_prefix = json.dumps({"id": "f1"}) + "\n" + json.dumps({"id": "f2"}) + "\n"
        for const in ("NaN", "Infinity", "-Infinity"):
            payload = f'{{"x":{const}}}'
            with self.subTest(target="jsonl", constant=const):
                _write_file(self.d, "forecasts/BTC/2026-12.jsonl", jsonl_prefix + payload + "\n")
                _git(self.d, "add", "-A")
                with self.assertRaisesRegex(li.IntegrityError, "non-standard JSON constant"):
                    self._validate()
                _git(self.d, "reset", "-q", "--hard", self.base)

            with self.subTest(target="summary.json", constant=const):
                _write_file(self.d, "summary.json", payload)
                _git(self.d, "add", "-A")
                with self.assertRaisesRegex(li.IntegrityError, "non-standard JSON constant"):
                    self._validate()
                _git(self.d, "reset", "-q", "--hard", self.base)

            with self.subTest(target="raw_archive", constant=const):
                raw_bytes = payload.encode("utf-8")
                sha = hashlib.sha256(raw_bytes).hexdigest()
                raw_rel = f"context/defillama-stablecoins/raw/{sha}.json.gz"
                _write_file(self.d, raw_rel, gzip.compress(raw_bytes))
                _git(self.d, "add", "-A")
                with self.assertRaisesRegex(li.IntegrityError, "non-standard JSON constant"):
                    self._validate()
                _git(self.d, "reset", "-q", "--hard", self.base)


class CollectPublishWorkflowEndToEndTests(unittest.TestCase):
    """Execute the real stage, prepare, validate, and push blocks against a local bare remote."""

    @classmethod
    def setUpClass(cls) -> None:
        cls.stage_script = _extract_step_script("Package ledger changes for publish job")
        cls.prepare_script = _extract_step_script("Prepare ledger worktree from bundle")
        cls.validate_script = _extract_step_script("Validate ledger integrity (fail closed)")
        cls.push_script = _extract_step_script("Commit and push new data")

    def _run_bash(self, script: str, cwd: str, env: dict[str, str]) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            ["bash", "-e", "-c", script],
            cwd=cwd,
            env={
                **os.environ,
                "GIT_AUTHOR_NAME": "test",
                "GIT_AUTHOR_EMAIL": "t@example.com",
                "GIT_COMMITTER_NAME": "test",
                "GIT_COMMITTER_EMAIL": "t@example.com",
                **env,
            },
            capture_output=True,
            text=True,
        )

    def _parse_outputs(self, output_file: str) -> dict[str, str]:
        data: dict[str, str] = {}
        with open(output_file, encoding="utf-8") as f:
            for line in f:
                if "=" in line:
                    k, v = line.rstrip("\n").split("=", 1)
                    data[k] = v
        return data

    def _setup_workspace(self, orphan: bool = False):
        tmp = tempfile.TemporaryDirectory()
        d = tmp.name
        remote = os.path.join(d, "remote.git")
        _git(d, "init", "-q", "--bare", "-b", "ledger", remote)
        collect_ws = os.path.join(d, "collect")
        publish_ws = os.path.join(d, "publish")
        os.makedirs(collect_ws)
        os.makedirs(publish_ws)

        # Copy trusted scripts/ into publish workspace
        shutil.copytree(SCRIPTS_DIR, os.path.join(publish_ws, "scripts"))
        _git(publish_ws, "init", "-q", "-b", "main")
        _git(publish_ws, "remote", "add", "origin", f"file://{remote}")

        base_sha = ""
        if orphan:
            os.makedirs(os.path.join(collect_ws, "ledger"))
            led = os.path.join(collect_ws, "ledger")
            _git(led, "init", "-q", "-b", "ledger")
            _write_file(led, "README.md", "# CryptoPredict X ledger\n")
            _write_file(led, "summary.json", json.dumps({"ok": True}))
            _write_file(led, "candles/hyperliquid-perp/BTC/15m/2026-12.csv", CANDLE_HEADER + CANDLE_ROW_1)
            _write_file(led, "forecasts/BTC/2026-12.jsonl", '{"id":"f1"}\n')
        else:
            seed = os.path.join(d, "seed")
            _git(d, "clone", "-q", f"file://{remote}", seed)
            _git(seed, "checkout", "-q", "-b", "ledger")
            _write_file(seed, "README.md", "# CryptoPredict X ledger\n")
            _write_file(seed, "summary.json", json.dumps({"ok": True, "n": 1}))
            _write_file(seed, "candles/hyperliquid-perp/BTC/15m/2026-12.csv", CANDLE_HEADER + CANDLE_ROW_1)
            _write_file(seed, "forecasts/BTC/2026-12.jsonl", '{"id":"f1"}\n')
            _git(seed, "add", "-A")
            _git(seed, "commit", "-q", "-m", "seed ledger")
            _git(seed, "push", "-q", "origin", "ledger")
            base_sha = _git(seed, "rev-parse", "HEAD").strip()

            _git(collect_ws, "clone", "-q", f"file://{remote}", "ledger")
            _git(os.path.join(collect_ws, "ledger"), "checkout", "-q", "-B", "ledger")

        return tmp, remote, collect_ws, publish_ws, base_sha

    def _run_pipeline(
        self,
        collect_ws: str,
        publish_ws: str,
        base_sha: str,
        orphan: bool,
        before_prepare=None,
    ) -> tuple[str, subprocess.CompletedProcess[str]]:
        out_file = os.path.join(collect_ws, "gh_output.txt")
        open(out_file, "w").close()
        r_stage = self._run_bash(
            self.stage_script,
            collect_ws,
            {
                "GITHUB_WORKSPACE": collect_ws,
                "GITHUB_OUTPUT": out_file,
                "LEDGER_IS_ORPHAN": "true" if orphan else "false",
                "LEDGER_BASE_SHA": base_sha,
            },
        )
        self.assertEqual(r_stage.returncode, 0, r_stage.stderr)
        outputs = self._parse_outputs(out_file)
        self.assertEqual(outputs["has_changes"], "true")

        shutil.copy2(
            os.path.join(collect_ws, "ledger-update.bundle"),
            os.path.join(publish_ws, "ledger-update.bundle"),
        )
        if before_prepare:
            before_prepare()

        # Replace GitHub URL rewrite on orphan clone so local bare remote is targeted
        prepare_script = self.prepare_script.replace(
            'git -C ledger remote set-url origin "https://github.com/${TARGET_REPO}.git"',
            'git -C ledger remote set-url origin "$(git remote get-url origin)"',
        )
        publish_out = os.path.join(publish_ws, "publish_output.txt")
        env = {
            "LEDGER_IS_ORPHAN": outputs["is_orphan"],
            "LEDGER_BASE_SHA": outputs["base_sha"],
            "TARGET_REPO": "local/test",
            "GH_TOKEN": "secret-token-value",
            "GITHUB_OUTPUT": publish_out,
        }
        r_prep = self._run_bash(prepare_script, publish_ws, env)
        if r_prep.returncode != 0:
            return "prepare", r_prep
        r_val = self._run_bash(self.validate_script, publish_ws, env)
        if r_val.returncode != 0:
            return "validate", r_val
        r_push = self._run_bash(self.push_script, publish_ws, env)
        return "push", r_push

    def test_honest_append_publishes_with_skip_marker_and_masks_b64(self) -> None:
        tmp, remote, cws, pws, base = self._setup_workspace()
        try:
            led = os.path.join(cws, "ledger")
            _write_file(led, "forecasts/BTC/2026-12.jsonl", '{"id":"f1"}\n{"id":"f2"}\n')
            _write_file(led, "candles/hyperliquid-perp/BTC/15m/2026-12.csv", CANDLE_HEADER + CANDLE_ROW_1 + CANDLE_ROW_2)
            _write_file(led, "summary.json", json.dumps({"ok": True, "n": 2}))
            stage, r = self._run_pipeline(cws, pws, base, orphan=False)
            self.assertEqual((stage, r.returncode), ("push", 0), r.stdout + r.stderr)
            subj = _git(remote, "log", "-1", "--format=%s", "ledger").strip()
            self.assertTrue(subj.startswith("[CF-Pages-Skip] collect: "), subj)
            self.assertIn("::add-mask::", r.stdout)
        finally:
            tmp.cleanup()

    def test_stale_remote_aborts_without_overwrite(self) -> None:
        tmp, remote, cws, pws, base = self._setup_workspace()
        try:
            led = os.path.join(cws, "ledger")
            _write_file(led, "forecasts/BTC/2026-12.jsonl", '{"id":"f1"}\n{"id":"f2"}\n')
            moved_sha = []

            def advance_remote():
                other = os.path.join(tmp.name, "other")
                _git(tmp.name, "clone", "-q", f"file://{remote}", other)
                _git(other, "checkout", "-q", "ledger")
                _write_file(other, "forecasts/BTC/2026-12.jsonl", '{"id":"f1"}\n{"id":"other"}\n')
                _git(other, "add", "-A")
                _git(other, "commit", "-q", "-m", "external push")
                _git(other, "push", "-q", "origin", "ledger")
                moved_sha.append(_git(other, "rev-parse", "HEAD").strip())

            stage, r = self._run_pipeline(cws, pws, base, orphan=False, before_prepare=advance_remote)
            self.assertEqual(stage, "prepare")
            self.assertNotEqual(r.returncode, 0)
            self.assertIn("aborting stale publish", r.stdout + r.stderr)
            self.assertEqual(_git(remote, "rev-parse", "ledger").strip(), moved_sha[0])
        finally:
            tmp.cleanup()

    def test_first_run_orphan_initializes_without_skip_marker(self) -> None:
        tmp, remote, cws, pws, base = self._setup_workspace(orphan=True)
        try:
            stage, r = self._run_pipeline(cws, pws, base, orphan=True)
            self.assertEqual((stage, r.returncode), ("push", 0), r.stdout + r.stderr)
            subj = _git(remote, "log", "-1", "--format=%s", "ledger").strip()
            self.assertFalse(subj.startswith("[CF-Pages-Skip]"), subj)
            files = _git(remote, "ls-tree", "-r", "--name-only", "ledger").splitlines()
            self.assertIn("README.md", files)
            self.assertIn("summary.json", files)
        finally:
            tmp.cleanup()

    def test_claude_tampered_bundle_is_rejected_and_remote_unchanged(self) -> None:
        tmp, remote, cws, pws, base = self._setup_workspace()
        try:
            led = os.path.join(cws, "ledger")
            # Reproduce Claude's 5-way tampered bundle: rewrite JSONL, delete README,
            # add executable script, add symlink, add 3 MB binary.
            _write_file(led, "forecasts/BTC/2026-12.jsonl", '{"id":"rewritten"}\n')
            os.remove(os.path.join(led, "README.md"))
            _write_file(led, "evil/payload.sh", "#!/bin/sh\necho pwn\n", mode=0o755)
            os.symlink("/etc/passwd", os.path.join(led, "badlink"))
            _write_file(led, "events/blob.bin", b"\x00" * (3 * 1024 * 1024))

            stage, r = self._run_pipeline(cws, pws, base, orphan=False)
            self.assertEqual(stage, "validate")
            self.assertNotEqual(r.returncode, 0)
            self.assertIn("::error::Ledger integrity check failed", r.stderr)
            self.assertEqual(_git(remote, "rev-parse", "ledger").strip(), base)
        finally:
            tmp.cleanup()

    def test_orphan_bundle_with_site_file_is_rejected_and_remote_stays_empty(self) -> None:
        tmp, remote, cws, pws, base = self._setup_workspace(orphan=True)
        try:
            _write_file(os.path.join(cws, "ledger"), "site/injected.html", "<h1>bad</h1>")
            stage, r = self._run_pipeline(cws, pws, base, orphan=True)
            self.assertEqual(stage, "validate")
            self.assertNotEqual(r.returncode, 0)
            refs = _git(remote, "for-each-ref").strip()
            self.assertEqual(refs, "")
        finally:
            tmp.cleanup()

    def test_nan_jsonl_append_rejected_and_remote_unchanged(self) -> None:
        tmp, remote, cws, pws, base = self._setup_workspace()
        try:
            led = os.path.join(cws, "ledger")
            _write_file(led, "forecasts/BTC/2026-12.jsonl", '{"id":"f1"}\n{"x":NaN}\n')
            stage, r = self._run_pipeline(cws, pws, base, orphan=False)
            self.assertEqual(stage, "validate")
            self.assertNotEqual(r.returncode, 0)
            self.assertIn("non-standard JSON constant", r.stderr)
            self.assertEqual(_git(remote, "rev-parse", "ledger").strip(), base)
        finally:
            tmp.cleanup()

    def test_multi_commit_orphan_bundle_rejected_and_remote_stays_empty(self) -> None:
        tmp, remote, cws, pws, _base = self._setup_workspace(orphan=True)
        try:
            led = os.path.join(cws, "ledger")
            # Commit 1 adds a secret/junk file; commit 2 removes it so final tree looks clean.
            _write_file(led, "leaked-secret.txt", "TOP_SECRET=1\n")
            _git(led, "add", "-A")
            _git(led, "commit", "-q", "-m", "orphan commit 1 with junk")
            os.remove(os.path.join(led, "leaked-secret.txt"))
            _git(led, "add", "-A")
            _git(led, "commit", "-q", "-m", "orphan commit 2 removes junk")
            bundle_path = os.path.join(cws, "ledger-update.bundle")
            _git(led, "bundle", "create", bundle_path, "HEAD")
            shutil.copy2(bundle_path, os.path.join(pws, "ledger-update.bundle"))

            prepare_script = self.prepare_script.replace(
                'git -C ledger remote set-url origin "https://github.com/${TARGET_REPO}.git"',
                'git -C ledger remote set-url origin "$(git remote get-url origin)"',
            )
            env = {
                "LEDGER_IS_ORPHAN": "true",
                "LEDGER_BASE_SHA": "",
                "TARGET_REPO": "local/test",
                "GH_TOKEN": "secret-token-value",
            }
            r_prep = self._run_bash(prepare_script, pws, env)
            self.assertEqual(r_prep.returncode, 0, r_prep.stdout + r_prep.stderr)
            r_val = self._run_bash(self.validate_script, pws, env)
            self.assertNotEqual(r_val.returncode, 0)
            self.assertIn("exactly 1 commit", r_val.stderr)
            self.assertEqual(_git(remote, "for-each-ref").strip(), "")
        finally:
            tmp.cleanup()


class PostPublishVerifyJobTests(unittest.TestCase):
    """Regression tests for the QUI-68 read-only post-publish verify job."""

    @classmethod
    def setUpClass(cls) -> None:
        with open(WORKFLOW_PATH, encoding="utf-8") as f:
            text = f.read()
        cls.verify_section = text[text.index("\n  verify:\n") :]
        cls.checkout_script = _extract_step_script("Check out ledger at pushed SHA (read-only)")

    def test_verify_job_pins_all_actions_and_has_no_write_credentials(self) -> None:
        self.assertIn("needs: publish", self.verify_section)
        self.assertIn("contents: read", self.verify_section)
        self.assertNotIn("contents: write", self.verify_section)
        self.assertNotIn("GH_TOKEN", self.verify_section)
        self.assertNotIn("RESEARCH_READ_TOKEN", self.verify_section)
        self.assertNotIn("actions/cache", self.verify_section)
        self.assertNotIn("key: collect-", self.verify_section)
        self.assertNotIn("restore-keys:", self.verify_section)
        self.assertIn("keeper_recovery.py", self.verify_section)
        uses_lines = [line.strip() for line in self.verify_section.splitlines() if line.strip().startswith("- uses:")]
        self.assertGreaterEqual(len(uses_lines), 1)
        for line in uses_lines:
            self.assertRegex(line, r"@[0-9a-f]{40}\b", f"unpinned action in verify job: {line}")

    def test_checkout_script_rejects_invalid_sha_and_checks_out_exact_sha(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        try:
            remote = os.path.join(tmp.name, "remote.git")
            seed = os.path.join(tmp.name, "seed")
            ws = os.path.join(tmp.name, "ws")
            _git(tmp.name, "init", "-q", "--bare", "-b", "ledger", remote)
            os.makedirs(seed)
            _git(seed, "init", "-q", "-b", "ledger")
            _write_file(seed, "README.md", "# test\n")
            _git(seed, "add", "-A")
            _git(seed, "commit", "-q", "-m", "initial")
            _git(seed, "remote", "add", "origin", f"file://{remote}")
            _git(seed, "push", "-q", "origin", "ledger")
            sha = _git(seed, "rev-parse", "HEAD").strip()

            os.makedirs(ws)
            _git(ws, "init", "-q")
            _git(ws, "remote", "add", "origin", f"file://{remote}")

            for bad_sha in ("", "main", "deadbeef", sha[:-1] + "Z"):
                with self.subTest(bad_sha=bad_sha):
                    r = subprocess.run(
                        ["bash", "-euo", "pipefail", "-c", self.checkout_script],
                        cwd=ws,
                        env={**os.environ, "PUSHED_SHA": bad_sha},
                        capture_output=True,
                        text=True,
                    )
                    self.assertNotEqual(r.returncode, 0)
                    self.assertIn("Invalid pushed SHA format", r.stdout + r.stderr)

            r_ok = subprocess.run(
                ["bash", "-euo", "pipefail", "-c", self.checkout_script],
                cwd=ws,
                env={**os.environ, "PUSHED_SHA": sha},
                capture_output=True,
                text=True,
            )
            self.assertEqual(r_ok.returncode, 0, r_ok.stdout + r_ok.stderr)
            self.assertEqual(_git(os.path.join(ws, "ledger"), "rev-parse", "HEAD").strip(), sha)
        finally:
            tmp.cleanup()


if __name__ == "__main__":
    unittest.main()
