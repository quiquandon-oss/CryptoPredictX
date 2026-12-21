#!/usr/bin/env python3
"""Offline disposable-data rehearsal for the QUI-75 Foufi retention/takedown runbook.

Operates exclusively inside an isolated temporary directory using synthetic sentinel
strings. Never accesses the network, live YouTube feed, private repositories, public
ledger, GitHub Actions, secrets, or production data.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any

TITLE_SENTINEL = "SYNTH_FOUFI_TITLE_SENTINEL_QUI75_DO_NOT_LEAK"
DESC_SENTINEL = "SYNTH_FOUFI_DESC_SENTINEL_QUI75_DO_NOT_LEAK"
TARGET_REL = "private/foufi/2026-12.jsonl"
PUBLIC_REL = "public/foufi_metadata/2026-12.jsonl"
LOCK_REL = ".foufi-writer.lock"


def _git(cwd: Path, *args: str, env: dict[str, str] | None = None) -> subprocess.CompletedProcess[str]:
    merged = os.environ.copy()
    merged["GIT_AUTHOR_NAME"] = "Disposable Rehearsal"
    merged["GIT_AUTHOR_EMAIL"] = "rehearsal@example.invalid"
    merged["GIT_COMMITTER_NAME"] = "Disposable Rehearsal"
    merged["GIT_COMMITTER_EMAIL"] = "rehearsal@example.invalid"
    merged["FILTER_BRANCH_SQUELCH_WARNING"] = "1"
    if env:
        merged.update(env)
    return subprocess.run(
        ["git", *args],
        cwd=str(cwd),
        env=merged,
        text=True,
        capture_output=True,
        check=True,
    )


def _check_foufi_enabled_gate(enabled_value: str | None) -> tuple[bool, str]:
    """Simulate the real collect.yml FOUFI_ENABLED gate."""
    if enabled_value == "true":
        return True, "foufi_gate: enabled (disposable synthetic mode only)"
    return False, "foufi_gate: disabled (FOUFI_ENABLED != true); skipping with no write"


def _acquire_single_writer_lock(repo: Path, owner: str) -> tuple[bool, str]:
    """Exclusive lockfile guard preventing concurrent writers during collect/rewrite."""
    lock_path = repo / LOCK_REL
    try:
        fd = os.open(str(lock_path), os.O_CREAT | os.O_EXCL | os.O_WRONLY)
    except FileExistsError:
        return False, "single_writer: blocked (active writer lock present)"
    try:
        os.write(fd, owner.encode("ascii"))
    finally:
        os.close(fd)
    return True, "single_writer: acquired"


def _release_single_writer_lock(repo: Path) -> None:
    lock_path = repo / LOCK_REL
    if lock_path.exists():
        lock_path.unlink()


def _assert_no_sentinels(blobs: dict[str, str]) -> None:
    for label, content in blobs.items():
        if TITLE_SENTINEL in content or DESC_SENTINEL in content:
            raise AssertionError(f"synthetic sentinel leaked in {label}")


def run_rehearsal() -> dict[str, Any]:
    """Run all disposable-data runbook rehearsal checks and return structured evidence."""
    captured_logs: dict[str, str] = {}

    with tempfile.TemporaryDirectory(prefix="qui75-rehearsal-") as tmp:
        root = Path(tmp)
        repo = root / "disposable-private-repo"
        repo.mkdir()
        _git(repo, "init", "-b", "main")

        # 1. FOUFI_ENABLED gate: disabled must write nothing.
        allowed_off, msg_off = _check_foufi_enabled_gate("false")
        captured_logs["gate_off_stdout"] = msg_off
        if allowed_off:
            raise AssertionError("FOUFI_ENABLED=false must not allow collection")
        allowed_unset, msg_unset = _check_foufi_enabled_gate(None)
        captured_logs["gate_unset_stdout"] = msg_unset
        if allowed_unset:
            raise AssertionError("unset FOUFI_ENABLED must not allow collection")

        # 2. Seed synthetic Storage B split (disposable only).
        allowed_on, msg_on = _check_foufi_enabled_gate("true")
        captured_logs["gate_on_stdout"] = msg_on
        if not allowed_on:
            raise AssertionError("FOUFI_ENABLED=true must permit disposable synthetic write")

        private_file = repo / TARGET_REL
        private_file.parent.mkdir(parents=True)
        private_file.write_text(
            json.dumps(
                {
                    "video_id": "SYNTH0001",
                    "version": 1,
                    "title": TITLE_SENTINEL,
                    "description": DESC_SENTINEL,
                }
            )
            + "\n",
            encoding="utf-8",
        )
        public_file = repo / PUBLIC_REL
        public_file.parent.mkdir(parents=True)
        public_record = {
            "video_id": "SYNTH0001",
            "published_utc": "2026-12-21T00:00:00Z",
            "first_seen_utc": "2026-12-21T00:07:00Z",
            "version": 1,
            "title_sha256": "0" * 64,
            "description_sha256": "1" * 64,
            "content_sha256": "2" * 64,
            "features": {"cat_macro_rates": True},
        }
        public_file.write_text(json.dumps(public_record) + "\n", encoding="utf-8")
        captured_logs["public_ledger_fixture"] = public_file.read_text(encoding="utf-8")
        captured_logs["step_summary"] = (
            "Foufi disposable rehearsal: processed=1 skipped=0 error_count=0"
        )

        _git(repo, "add", "-A")
        _git(repo, "commit", "-m", "seed disposable synthetic Storage B record")
        before_sha = _git(repo, "rev-parse", "HEAD").stdout.strip()

        # Secondary branch and tag referencing the pre-rewrite commit.
        _git(repo, "branch", "secondary-copy")
        _git(repo, "tag", "synthetic-v1")

        # 3. Single-writer guard: block concurrent writer, then clear before rewrite.
        ok1, log1 = _acquire_single_writer_lock(repo, "collector-1")
        ok2, log2 = _acquire_single_writer_lock(repo, "takedown-rewriter")
        captured_logs["single_writer_first"] = log1
        captured_logs["single_writer_blocked"] = log2
        if not ok1 or ok2:
            raise AssertionError("single-writer lock failed to block concurrent writer")
        _release_single_writer_lock(repo)
        ok3, log3 = _acquire_single_writer_lock(repo, "takedown-rewriter")
        captured_logs["single_writer_after_release"] = log3
        if not ok3:
            raise AssertionError("single-writer lock failed to acquire after release")

        # 4. Synthetic backup containing sentinels (simulates pre-expiry backup copy).
        backup_dir = root / "synthetic-backup"
        backup_dir.mkdir()
        shutil.copy2(private_file, backup_dir / "pre-expiry-2026-12.jsonl")
        if not (backup_dir / "pre-expiry-2026-12.jsonl").exists():
            raise AssertionError("synthetic backup creation failed")

        # 5. History rewrite across all refs (main, secondary-copy, synthetic-v1).
        _git(
            repo,
            "filter-branch",
            "--force",
            "--index-filter",
            f"git rm --cached --ignore-unmatch {TARGET_REL}",
            "--tag-name-filter",
            "cat",
            "--prune-empty",
            "--",
            "--all",
        )
        # Drop filter-branch original refs backup and run strict fsck.
        for ref_line in _git(
            repo, "for-each-ref", "--format=%(refname)", "refs/original/"
        ).stdout.splitlines():
            if ref_line.strip():
                _git(repo, "update-ref", "-d", ref_line.strip())
        _git(repo, "reflog", "expire", "--expire=now", "--all")
        _git(repo, "gc", "--prune=now")
        fsck_out = _git(repo, "fsck", "--full", "--strict")
        captured_logs["fsck_stdout"] = fsck_out.stdout
        captured_logs["fsck_stderr"] = fsck_out.stderr

        after_sha = _git(repo, "rev-parse", "main").stdout.strip()
        if after_sha == before_sha:
            raise AssertionError("expected rewritten main SHA to differ from before SHA")

        checked_refs = ["main", "secondary-copy", "synthetic-v1"]
        for ref in checked_refs:
            tree = _git(repo, "ls-tree", "-r", "--name-only", ref).stdout.splitlines()
            if TARGET_REL in tree:
                raise AssertionError(f"target file still present in ref {ref}")

        # 6. Backup expiry/deletion + clean restore non-reintroduction.
        shutil.rmtree(backup_dir)
        if backup_dir.exists():
            raise AssertionError("expired synthetic backup was not deleted")

        clean_bundle = root / "clean-post-rewrite.bundle"
        _git(repo, "bundle", "create", str(clean_bundle), "--all")
        restored = root / "restored-repo"
        _git(root, "clone", str(clean_bundle), str(restored))
        restored_tree = _git(restored, "ls-tree", "-r", "--name-only", "HEAD").stdout.splitlines()
        if TARGET_REL in restored_tree:
            raise AssertionError("target file reintroduced on restore from clean bundle")
        restored_log = _git(restored, "log", "-p", "--all").stdout
        captured_logs["restored_git_log"] = restored_log

        _release_single_writer_lock(repo)

        # 7. Sentinel scan across EVERY captured stdout, stderr, summary, public fixture, and restored history.
        _assert_no_sentinels(captured_logs)

        return {
            "status": "PASS",
            "before_sha": before_sha,
            "after_sha": after_sha,
            "checked_refs": checked_refs,
            "gate_checks": {"false": "denied", "unset": "denied", "true_disposable": "allowed"},
            "single_writer_guard": "PASS",
            "fsck": "PASS",
            "backup_deleted": True,
            "restore_reintroduced_sentinels": False,
            "sentinel_scan": "PASS",
            "scanned_channels": sorted(captured_logs.keys()),
        }


def main() -> int:
    result = run_rehearsal()
    print(json.dumps(result, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    sys.exit(main())
