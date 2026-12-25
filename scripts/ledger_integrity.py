#!/usr/bin/env python3
"""Trusted publish-side ledger bundle integrity validator (QUI-64).

Standard library only. Executed from the trusted `scripts/` checkout in the
`publish` job of `.github/workflows/collect.yml` BEFORE any commit or push.
Never executes code from the ledger tree or artifact bundle.

Rules (calibrated against `origin/ledger` history and `cpx-ledger`):
  1. Strict path allowlist: only `summary.json`, `README.md` (add-only on the
     orphan first run), and paths under `candles/`, `context/`, `events/`,
     `features/`, `forecasts/`, `outcomes/`. Rejects `.github/`,
     `.gitattributes`, `.gitmodules`, `site/`, dotfiles, traversal (`..`),
     absolute paths, backslashes, non-ASCII, and case lookalikes.
  2. No deletions, no renames, no type changes (status `A` or `M` only;
     evaluated with `--no-renames`).
  3. Regular files only: mode must be `100644` (rejects symlinks `120000`,
     executables `100755`, submodules `160000`).
  4. Append-only semantics:
     - Existing `*.jsonl` files must keep the prior bytes as an exact prefix.
       Every appended line (and every line of a newly added `*.jsonl`) must
       end with `\\n` and parse as a strict RFC 8259 JSON object (rejecting
       `NaN`, `Infinity`, and `-Infinity` so Rust `serde_json` / `cpx-verify`
       can always read the append-only history).
     - Existing `candles/**/*.csv` files must keep the prior bytes as an exact
       prefix. Every appended line must end with `\\n`, be valid single-line
       UTF-8 without control characters, and match the header column count.
     - `summary.json` may be added or replaced if it parses as a strict JSON object.
     - `README.md` may only be added on the orphan first run.
     - Files under `context/**/raw/` are add-only, must be named
       `<sha256>.json.gz`, must decompress cleanly within size bounds as valid
       strict JSON, and `<sha256>` must match the SHA-256 of the **decompressed**
       bytes (matching `crates/cpx-ledger/src/context_main.rs`).
  5. Conservative size caps (tunable via CLI flags):
     - `--max-file-bytes`: default 25 MiB per file.
     - `--max-push-bytes`: default 2 MiB total added/replaced payload per push.
     - `--max-raw-decompressed-bytes`: default 25 MiB per gzip archive.
  6. Clean working tree: rejects any unstaged or untracked file so nothing
     outside the validated tree can be staged later.
  7. Orphan single-commit root: `--orphan` requires `HEAD` to be a single root
     commit with no parents (`rev-list --count HEAD == 1`), preventing hidden
     files or junk in earlier commits of a multi-commit orphan bundle.

Any violation prints a `::error::` line and exits non-zero (fail closed).
"""
from __future__ import annotations

import argparse
import gzip
import hashlib
import io
import json
import re
import subprocess
import sys
import zlib

EMPTY_TREE = "4b825dc642cb6eb9a060e54bf8d69288fbee4904"
ALLOWED_ROOT_FILES = frozenset({"summary.json", "README.md"})
ALLOWED_TOP_DIRS = frozenset({
    "candles",
    "context",
    "events",
    "features",
    "forecasts",
    "outcomes",
})
ALLOWED_MODE = "100644"
DEFAULT_MAX_FILE_BYTES = 25 * 1024 * 1024
DEFAULT_MAX_PUSH_BYTES = 2 * 1024 * 1024
DEFAULT_MAX_RAW_DECOMPRESSED_BYTES = 25 * 1024 * 1024

SAFE_PATH_RE = re.compile(r"^[A-Za-z0-9._/-]+$")
SHA256_RE = re.compile(r"^[0-9a-f]{64}$")
# The only fields a new public ETF feature row may carry (models/etf_features.py). Owner decision 132: no exact flow.
ETF_FEATURE_KEYS = frozenset({
    "feature_set", "asset_path", "asset", "origin_ms", "origin_utc", "created_at",
    "status", "invalid_reason", "flow_3d_usd_m", "flow_step_usd_m",
    "last_flow_date", "last_flow_age_days", "snapshot_first_seen_utc", "snapshot_sha256",
})
ETF_FLOW_STEP = 250


class IntegrityError(RuntimeError):
    """Raised when a proposed ledger update violates integrity rules."""


def _git_bytes(args: list[str], cwd: str | None) -> bytes:
    try:
        out = subprocess.run(
            ["git", "-c", "core.quotepath=off", *args],
            cwd=cwd,
            capture_output=True,
            check=True,
        )
    except (subprocess.CalledProcessError, OSError) as exc:
        raise IntegrityError(f"git command failed: git {' '.join(args)}") from exc
    return out.stdout


def validate_path(path: str) -> list[str]:
    if not path:
        raise IntegrityError("empty path rejected")
    if path.startswith("/") or path.endswith("/") or "//" in path:
        raise IntegrityError(f"malformed path rejected: {path!r}")
    if not SAFE_PATH_RE.match(path):
        raise IntegrityError(f"path contains disallowed characters: {path!r}")
    parts = path.split("/")
    for part in parts:
        if part in ("", ".", "..") or part.startswith("."):
            raise IntegrityError(f"disallowed path segment in {path!r}")
    if len(parts) == 1:
        if parts[0] not in ALLOWED_ROOT_FILES:
            raise IntegrityError(f"root file not in allowlist: {path!r}")
        return parts
    if parts[0] not in ALLOWED_TOP_DIRS:
        raise IntegrityError(f"top-level directory not in allowlist: {path!r}")
    return parts


def is_context_raw_path(parts: list[str]) -> bool:
    return len(parts) >= 3 and parts[0] == "context" and "raw" in parts[1:-1]


MAX_JSON_DEPTH = 64


def _reject_json_constant(token: str) -> None:
    raise ValueError(f"non-standard JSON constant {token!r}")


def _parse_float_finite(token: str) -> float:
    value = float(token)
    if value in (float("inf"), float("-inf")) or value != value:
        raise ValueError(f"number out of range {token[:32]!r}")
    return value


def _parse_int_finite(token: str) -> int:
    value = int(token)
    try:
        float(value)  # serde_json (no arbitrary_precision) reads big ints as f64
    except OverflowError as exc:
        raise ValueError("integer out of range") from exc
    return value


def _check_value_shape(obj: object) -> None:
    """Iteratively cap depth and require every string/key to be UTF-8 encodable."""
    stack: list[tuple[object, int]] = [(obj, 1)]
    while stack:
        node, depth = stack.pop()
        if depth > MAX_JSON_DEPTH:
            raise ValueError(f"nesting deeper than {MAX_JSON_DEPTH}")
        if isinstance(node, str):
            node.encode("utf-8")  # lone surrogate -> UnicodeEncodeError
        elif isinstance(node, dict):
            for key, value in node.items():
                key.encode("utf-8")
                stack.append((value, depth + 1))
        elif isinstance(node, list):
            stack.extend((value, depth + 1) for value in node)


def _strict_json_loads(text: str, label: str) -> object:
    try:
        obj = json.loads(
            text,
            parse_constant=_reject_json_constant,
            parse_float=_parse_float_finite,
            parse_int=_parse_int_finite,
        )
        _check_value_shape(obj)
        return obj
    except RecursionError as exc:
        raise IntegrityError(f"{label}: invalid JSON (nesting too deep)") from exc
    except (json.JSONDecodeError, ValueError, UnicodeEncodeError) as exc:
        detail = exc.msg if isinstance(exc, json.JSONDecodeError) else str(exc)
        raise IntegrityError(f"{label}: invalid JSON ({detail})") from exc


def _check_json_object(data: bytes, label: str) -> None:
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise IntegrityError(f"{label}: invalid UTF-8") from exc
    obj = _strict_json_loads(text, label)
    if not isinstance(obj, dict):
        raise IntegrityError(f"{label}: expected a JSON object")


def _check_jsonl_appended(added: bytes, label: str) -> None:
    if not added:
        return
    if not added.endswith(b"\n"):
        raise IntegrityError(f"{label}: appended JSONL bytes must end with newline")
    try:
        text = added.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise IntegrityError(f"{label}: appended JSONL is not valid UTF-8") from exc
    for idx, line in enumerate(text.split("\n")[:-1], 1):
        if not line:
            raise IntegrityError(f"{label}: empty line at appended line {idx}")
        obj = _strict_json_loads(line, f"{label} appended line {idx}")
        if not isinstance(obj, dict):
            raise IntegrityError(
                f"{label}: appended line {idx} must be a JSON object"
            )


def _check_etf_feature_rows(added: bytes, label: str) -> None:
    for line in added.decode("utf-8").splitlines():
        row = _strict_json_loads(line, label)
        extra = sorted(set(row) - ETF_FEATURE_KEYS)
        if extra or any(isinstance(v, (dict, list)) for v in row.values()):
            raise IntegrityError(f"{label}: ETF feature row carries a field outside the allowlist")
        flow = row.get("flow_3d_usd_m")
        if flow is not None and (isinstance(flow, bool) or not isinstance(flow, int) or flow % ETF_FLOW_STEP):
            raise IntegrityError(f"{label}: ETF feature row carries an exact flow")


def _check_csv_appended(
    full_blob: bytes, added: bytes, is_add: bool, label: str
) -> None:
    if not added:
        return
    if not added.endswith(b"\n"):
        raise IntegrityError(f"{label}: appended CSV bytes must end with newline")
    try:
        full_text = full_blob.decode("utf-8")
        added_text = added.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise IntegrityError(f"{label}: CSV is not valid UTF-8") from exc
    if "\x00" in added_text or "\r" in added_text:
        raise IntegrityError(f"{label}: CSV contains disallowed control characters")
    header_line = full_text.split("\n", 1)[0]
    header_cols = header_line.split(",")
    if not header_line or len(header_cols) < 2:
        raise IntegrityError(f"{label}: missing or malformed CSV header")
    expected_cols = len(header_cols)
    if is_add and header_cols[0] != "open_time_utc":
        raise IntegrityError(f"{label}: unexpected candle CSV header {header_line!r}")
    for idx, line in enumerate(added_text.split("\n")[:-1], 1):
        if not line:
            raise IntegrityError(f"{label}: empty line at appended CSV line {idx}")
        if len(line.split(",")) != expected_cols:
            raise IntegrityError(
                f"{label}: column count mismatch at appended CSV line {idx}"
            )


def _decompress_bounded_gzip(data: bytes, max_bytes: int, label: str) -> bytes:
    chunks: list[bytes] = []
    total = 0
    try:
        with gzip.GzipFile(fileobj=io.BytesIO(data), mode="rb") as gz:
            while True:
                chunk = gz.read(min(65536, max_bytes - total + 1))
                if not chunk:
                    break
                total += len(chunk)
                if total > max_bytes:
                    raise IntegrityError(
                        f"{label}: decompressed raw archive exceeds {max_bytes} bytes"
                    )
                chunks.append(chunk)
    except IntegrityError:
        raise
    except (gzip.BadGzipFile, EOFError, OSError, zlib.error) as exc:
        raise IntegrityError(f"{label}: invalid gzip archive") from exc
    return b"".join(chunks)


def _check_clean_worktree(cwd: str | None, orphan: bool) -> None:
    raw = _git_bytes(["status", "--porcelain=v1", "-z", "-uall"], cwd)
    if not raw:
        return
    entries = [e for e in raw.split(b"\0") if e]
    if orphan:
        raise IntegrityError("orphan ledger working tree must be clean before publish")
    i = 0
    while i < len(entries):
        entry = entries[i]
        i += 1
        if len(entry) < 3:
            raise IntegrityError("unexpected git status output")
        xy = entry[:2].decode("ascii", errors="replace")
        path = entry[3:].decode("utf-8", errors="replace")
        if xy[0] in ("R", "C") or xy[1] in ("R", "C"):
            if i < len(entries):
                i += 1
            if xy[1] != " ":
                raise IntegrityError(f"unstaged change rejected ({xy}): {path!r}")
            continue
        if xy == "??":
            raise IntegrityError(f"untracked file rejected: {path!r}")
        if xy[1] != " ":
            raise IntegrityError(f"unstaged change rejected ({xy}): {path!r}")
        if "U" in xy or xy in ("DD", "AA"):
            raise IntegrityError(f"unmerged conflict rejected ({xy}): {path!r}")


def _parse_diff_raw_z(data: bytes) -> list[tuple[str, str, str, str, str, str]]:
    """Parse `git diff --raw --no-renames -z` output."""
    if not data:
        return []
    tokens = data.split(b"\0")
    records: list[tuple[str, str, str, str, str, str]] = []
    i = 0
    while i < len(tokens):
        header_b = tokens[i]
        i += 1
        if not header_b:
            continue
        header = header_b.decode("ascii", errors="replace")
        if not header.startswith(":"):
            raise IntegrityError(f"unexpected diff header: {header!r}")
        fields = header[1:].split()
        if len(fields) != 5:
            raise IntegrityError(f"malformed diff header: {header!r}")
        old_mode, new_mode, old_sha, new_sha, status = fields
        if i >= len(tokens):
            raise IntegrityError("truncated diff path output")
        path_b = tokens[i]
        i += 1
        try:
            path = path_b.decode("utf-8")
        except UnicodeDecodeError as exc:
            raise IntegrityError(f"non-UTF-8 path rejected: {path_b!r}") from exc
        records.append((old_mode, new_mode, old_sha, new_sha, status, path))
    return records


def validate_changes(
    cwd: str | None,
    base: str | None,
    orphan: bool,
    max_file_bytes: int = DEFAULT_MAX_FILE_BYTES,
    max_push_bytes: int = DEFAULT_MAX_PUSH_BYTES,
    max_raw_decompressed_bytes: int = DEFAULT_MAX_RAW_DECOMPRESSED_BYTES,
) -> dict[str, int]:
    """Validate staged/orphan ledger changes and fail closed on any violation."""
    if orphan and base:
        raise IntegrityError("cannot specify both --orphan and --base")
    if not orphan and not base:
        raise IntegrityError("either --base or --orphan is required")

    _check_clean_worktree(cwd, orphan=orphan)

    if orphan:
        rev_count = int(
            _git_bytes(["rev-list", "--count", "HEAD"], cwd).decode("ascii").strip()
        )
        if rev_count != 1:
            raise IntegrityError(
                f"orphan ledger bundle must contain exactly 1 commit, got {rev_count}"
            )
        parents = (
            _git_bytes(["rev-list", "--parents", "-n", "1", "HEAD"], cwd)
            .decode("ascii")
            .split()
        )
        if len(parents) != 1:
            raise IntegrityError(
                "orphan ledger HEAD must be a root commit with no parents"
            )
        diff_raw = _git_bytes(
            ["diff-tree", "-r", "--raw", "--no-renames", "-z", EMPTY_TREE, "HEAD"],
            cwd,
        )
    else:
        assert base is not None
        diff_raw = _git_bytes(
            ["diff", "--cached", "--raw", "--no-renames", "-z", base],
            cwd,
        )

    records = _parse_diff_raw_z(diff_raw)
    if not records:
        return {"files_checked": 0, "push_bytes": 0}

    push_bytes = 0
    for old_mode, new_mode, old_sha, new_sha, status, path in records:
        parts = validate_path(path)

        if status not in ("A", "M"):
            raise IntegrityError(
                f"disallowed git status {status!r} for {path!r} (deletions, renames, and type changes are forbidden)"
            )
        if new_mode != ALLOWED_MODE:
            raise IntegrityError(
                f"disallowed file mode {new_mode} for {path!r} (only {ALLOWED_MODE} regular files allowed)"
            )
        if status == "M" and old_mode != ALLOWED_MODE:
            raise IntegrityError(
                f"type/mode change from {old_mode} to {new_mode} rejected for {path!r}"
            )

        new_blob = _git_bytes(["cat-file", "-p", new_sha], cwd)
        if len(new_blob) > max_file_bytes:
            raise IntegrityError(
                f"{path}: file size {len(new_blob)} exceeds max {max_file_bytes} bytes"
            )

        if path == "README.md":
            if not (orphan and status == "A"):
                raise IntegrityError(
                    "README.md may only be added on the orphan first run"
                )
            push_bytes += len(new_blob)
        elif path == "summary.json":
            _check_json_object(new_blob, path)
            push_bytes += len(new_blob)
        elif re.fullmatch(r"context/defillama-stablecoins/status/\d{4}-\d{2}\.jsonl", path):
            old_blob = b"" if status == "A" else _git_bytes(["cat-file", "-p", old_sha], cwd)
            if not new_blob.startswith(old_blob):
                raise IntegrityError(
                    f"{path}: append-only violation (existing bytes were modified or removed)"
                )
            added = new_blob[len(old_blob) :]
            _check_jsonl_appended(added, path)
            for raw_line in added.decode("utf-8").splitlines():
                if not raw_line.strip():
                    continue
                # Run time and result only: no provider data and no error text.
                rec = _strict_json_loads(raw_line, path)
                if not (
                    isinstance(rec, dict)
                    and set(rec) == {"at", "status"}
                    and isinstance(rec["at"], str)
                    and re.fullmatch(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z", rec["at"], re.ASCII)
                    and rec["status"] in ("ok", "failed")
                ):
                    raise IntegrityError(f"{path}: invalid DeFiLlama run status record")
            push_bytes += len(added)
        elif parts[0] == "context" and len(parts) >= 2 and parts[1] == "defillama-stablecoins":
            if (
                len(parts) != 4
                or parts[2] != "metadata"
                or not parts[3].endswith(".jsonl")
            ):
                raise IntegrityError(
                    f"{path}: QUI-63 forbids DeFiLlama raw/full normalized data in public ledger bundles"
                )
            if status == "A":
                added = new_blob
            else:
                old_blob = _git_bytes(["cat-file", "-p", old_sha], cwd)
                if not new_blob.startswith(old_blob):
                    raise IntegrityError(
                        f"{path}: append-only violation (existing bytes were modified or removed)"
                    )
                added = new_blob[len(old_blob) :]
            _check_jsonl_appended(added, path)
            max_meta_line_bytes = 1024
            allowed_top = {
                "schema_version",
                "source",
                "date",
                "retrieved_at",
                "endpoints",
                "assets_raw_sha256",
                "chains_raw_sha256",
                "normalized_sha256",
                "validation",
                "rejected_count",
            }
            allowed_validation = {"status", "asset_count", "chain_count", "rejected_count"}
            allowed_endpoints = [
                "https://stablecoins.llama.fi/stablecoins?includePrices=true",
                "https://stablecoins.llama.fi/stablecoinchains",
            ]

            def _is_nonneg_int(val: object) -> bool:
                return isinstance(val, int) and not isinstance(val, bool) and val >= 0

            for raw_line in added.decode("utf-8").splitlines():
                if not raw_line.strip():
                    continue
                if len(raw_line.encode("utf-8")) > max_meta_line_bytes:
                    raise IntegrityError(
                        f"{path}: DeFiLlama metadata line exceeds max {max_meta_line_bytes} bytes"
                    )
                rec = _strict_json_loads(raw_line, path)
                if not isinstance(rec, dict) or set(rec.keys()) != allowed_top:
                    raise IntegrityError(
                        f"{path}: DeFiLlama metadata record keys must match strict allowlist exactly"
                    )
                if rec["schema_version"] != 1 or isinstance(rec["schema_version"], bool):
                    raise IntegrityError(f"{path}: invalid DeFiLlama schema_version")
                if rec["source"] != "defillama-stablecoins":
                    raise IntegrityError(f"{path}: invalid DeFiLlama source")
                if not (isinstance(rec["date"], str) and re.fullmatch(r"\d{4}-\d{2}-\d{2}", rec["date"])):
                    raise IntegrityError(f"{path}: invalid DeFiLlama date")
                if not (
                    isinstance(rec["retrieved_at"], str)
                    and re.fullmatch(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d+)?Z", rec["retrieved_at"])
                ):
                    raise IntegrityError(f"{path}: invalid DeFiLlama retrieved_at")
                if rec["endpoints"] != allowed_endpoints:
                    raise IntegrityError(f"{path}: invalid DeFiLlama endpoints list")
                for sha_key in ("assets_raw_sha256", "chains_raw_sha256", "normalized_sha256"):
                    val = rec[sha_key]
                    if not (isinstance(val, str) and SHA256_RE.match(val)):
                        raise IntegrityError(f"{path}: invalid DeFiLlama {sha_key}")
                val_obj = rec["validation"]
                if not isinstance(val_obj, dict) or set(val_obj.keys()) != allowed_validation:
                    raise IntegrityError(
                        f"{path}: DeFiLlama validation keys must match strict allowlist exactly"
                    )
                if val_obj["status"] not in ("OK", "PARTIAL"):
                    raise IntegrityError(f"{path}: invalid DeFiLlama validation.status")
                for cnt_key in ("asset_count", "chain_count", "rejected_count"):
                    if not _is_nonneg_int(val_obj[cnt_key]):
                        raise IntegrityError(f"{path}: invalid DeFiLlama validation.{cnt_key}")
                if not _is_nonneg_int(rec["rejected_count"]):
                    raise IntegrityError(f"{path}: invalid DeFiLlama rejected_count")
                if rec["rejected_count"] != val_obj["rejected_count"]:
                    raise IntegrityError(
                        f"{path}: DeFiLlama rejected_count must match validation.rejected_count"
                    )
            push_bytes += len(added)
        elif is_context_raw_path(parts):
            if status != "A":
                raise IntegrityError(f"{path}: files under context/**/raw/ are add-only")
            filename = parts[-1]
            if not filename.endswith(".json.gz"):
                raise IntegrityError(
                    f"{path}: raw context archive must end with .json.gz"
                )
            expected_sha = filename[: -len(".json.gz")]
            if not SHA256_RE.match(expected_sha):
                raise IntegrityError(
                    f"{path}: raw archive filename must be a 64-char lowercase SHA-256 hex digest"
                )
            decompressed = _decompress_bounded_gzip(
                new_blob, max_raw_decompressed_bytes, path
            )
            actual_sha = hashlib.sha256(decompressed).hexdigest()
            if actual_sha != expected_sha:
                raise IntegrityError(
                    f"{path}: decompressed SHA-256 {actual_sha} does not match filename {expected_sha}"
                )
            try:
                raw_text = decompressed.decode("utf-8")
            except UnicodeDecodeError as exc:
                raise IntegrityError(
                    f"{path}: decompressed raw archive is not valid UTF-8 JSON"
                ) from exc
            _strict_json_loads(raw_text, path)
            push_bytes += len(new_blob)
        elif path.endswith(".jsonl"):
            if status == "A":
                added = new_blob
            else:
                old_blob = _git_bytes(["cat-file", "-p", old_sha], cwd)
                if not new_blob.startswith(old_blob):
                    raise IntegrityError(
                        f"{path}: append-only violation (existing bytes were modified or removed)"
                    )
                added = new_blob[len(old_blob) :]
            _check_jsonl_appended(added, path)
            if parts[:2] == ["features", "etf"]:
                _check_etf_feature_rows(added, path)
            push_bytes += len(added)
        elif parts[0] == "candles" and path.endswith(".csv"):
            if status == "A":
                added = new_blob
            else:
                old_blob = _git_bytes(["cat-file", "-p", old_sha], cwd)
                if not new_blob.startswith(old_blob):
                    raise IntegrityError(
                        f"{path}: append-only violation (existing candle bytes were modified or removed)"
                    )
                added = new_blob[len(old_blob) :]
            _check_csv_appended(new_blob, added, is_add=(status == "A"), label=path)
            push_bytes += len(added)
        else:
            raise IntegrityError(
                f"{path}: unexpected file type under allowlisted directory"
            )

        if push_bytes > max_push_bytes:
            raise IntegrityError(
                f"push payload growth {push_bytes} bytes exceeds max {max_push_bytes} bytes"
            )

    return {"files_checked": len(records), "push_bytes": push_bytes}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Validate ledger publish bundle")
    parser.add_argument("--cwd", default=None, help="Path to ledger git worktree")
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--base", help="Expected remote base commit SHA")
    group.add_argument(
        "--orphan",
        action="store_true",
        help="Validate initial orphan HEAD commit against the empty tree",
    )
    parser.add_argument("--max-file-bytes", type=int, default=DEFAULT_MAX_FILE_BYTES)
    parser.add_argument("--max-push-bytes", type=int, default=DEFAULT_MAX_PUSH_BYTES)
    parser.add_argument(
        "--max-raw-decompressed-bytes",
        type=int,
        default=DEFAULT_MAX_RAW_DECOMPRESSED_BYTES,
    )
    args = parser.parse_args(argv)

    try:
        stats = validate_changes(
            cwd=args.cwd,
            base=args.base,
            orphan=args.orphan,
            max_file_bytes=args.max_file_bytes,
            max_push_bytes=args.max_push_bytes,
            max_raw_decompressed_bytes=args.max_raw_decompressed_bytes,
        )
    except IntegrityError as exc:
        print(f"::error::Ledger integrity check failed: {exc}", file=sys.stderr)
        return 1

    print(
        f"Ledger integrity OK: {stats['files_checked']} file(s), "
        f"{stats['push_bytes']} payload byte(s)."
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
