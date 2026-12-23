#!/usr/bin/env python3
"""Back up the private research store to an encrypted disk and test the restore.

Usage: python3 cpx_backup.py <existing folder on the encrypted disk>
The script does NOT encrypt. First check that the disk is encrypted, then create
an empty file named ENCRYPTED-DISK-CONFIRMED in that folder.
All copies, temporary ones too, stay in that folder. No data row is printed.
"""
import hashlib
import json
import os
import shutil
import stat
import subprocess
import sys
import tempfile
import time
from datetime import datetime, timezone
from pathlib import Path

URL = "https://github.com/cryptopredictx-org/CryptoPredictX-research.git"
MARKER = "ENCRYPTED-DISK-CONFIRMED"
EXCLUDED = "foufi"  # has its own 180-day and takedown rules: never copy it here
MIN_FREE = 2 * 1024**3


class Fail(Exception):
    pass


def git(*args, cwd=None, binary=False):
    r = subprocess.run(["git", *args], cwd=cwd, capture_output=True)
    if r.returncode:
        raise Fail(f"git {args[0]}: {r.stderr.decode(errors='replace').strip()}")
    return r.stdout if binary else r.stdout.decode(errors="replace").strip()


def remove(path):
    def writable(func, p, _):  # git objects are read-only on Windows
        os.chmod(p, stat.S_IWRITE)
        func(p)
    if Path(path).exists():
        shutil.rmtree(path, onerror=writable)


def remote_refs(url):
    pairs = (line.split("\t") for line in git("ls-remote", url).splitlines())
    return {ref: sha for sha, ref in pairs if ref != "HEAD" and not ref.endswith("^{}")}


def local_refs(repo):
    out = git("for-each-ref", "--format=%(refname) %(objectname)", cwd=repo)
    return dict(line.split(" ") for line in out.splitlines())


def inventory(repo, ref):
    """path -> SHA-256 of each file at ref."""
    names = git("ls-tree", "-r", "-z", "--name-only", ref, cwd=repo, binary=True)
    return {n: hashlib.sha256(git("cat-file", "blob", f"{ref}:{n}", cwd=repo, binary=True)).hexdigest()
            for n in names.decode().split("\0") if n}


def check_rows(repo, paths):
    files = lines = hashed = bad = 0
    for name in paths:
        if not name.endswith(".jsonl"):
            continue
        files += 1
        for line in git("cat-file", "blob", f"refs/heads/main:{name}", cwd=repo, binary=True).splitlines():
            if not line.strip():
                continue
            lines += 1
            try:
                row = json.loads(line)
            except ValueError:
                bad += 1
                continue
            raw = row.get("raw_response") if isinstance(row, dict) else None
            if isinstance(raw, dict) and "days" in raw:
                hashed += 1
                canon = json.dumps(raw["days"], sort_keys=True, separators=(",", ":"))
                if hashlib.sha256(canon.encode()).hexdigest() != row.get("days_sha256"):
                    bad += 1
    return files, lines, hashed, bad


def backup(dest, url):
    if not dest.is_dir():
        raise Fail("folder does not exist (is the disk mounted?)")
    if not (dest / MARKER).is_file():
        raise Fail(f"no {MARKER} file in the folder: check the disk is encrypted, then create it")
    if shutil.disk_usage(dest).free < MIN_FREE:
        raise Fail("less than 2 GB free on the disk")
    mount = dest
    while not os.path.ismount(mount) and mount != mount.parent:
        mount = mount.parent
    print(f"Destination volume: {mount} (check that this is your encrypted disk)")

    mirror = dest / "mirror.git"
    if mirror.exists():
        if git("config", "--get", "remote.origin.url", cwd=mirror) != url:
            raise Fail("existing mirror.git points to another repository")
    else:
        # Clone beside the target and rename: a failed clone leaves no partial mirror.
        first = Path(tempfile.mkdtemp(prefix="work-", dir=dest))
        try:
            git("clone", "--quiet", "--mirror", url, str(first / "mirror.git"))
            os.replace(first / "mirror.git", mirror)
        finally:
            remove(first)
    wanted = remote_refs(url)
    if "refs/heads/main" not in wanted:
        raise Fail("source has no main branch")
    git("fetch", "--quiet", "--prune", "origin", cwd=mirror)
    if local_refs(mirror) != wanted:
        raise Fail("source changed during the run: run again")
    history = git("log", "--all", "--name-only", "--pretty=format:", cwd=mirror)
    if EXCLUDED in (history + " ".join(wanted)).lower():
        remove(mirror)
        raise Fail("Foufi path or ref found: out of backup scope; no bundle made, mirror removed")

    now = datetime.now(timezone.utc)
    bundle = dest / f"cpx-{now:%Y%m%dT%H%M%SZ}.bundle"
    if bundle.exists():
        raise Fail("a backup with this name exists: run again")
    start = time.monotonic()
    tmp = Path(tempfile.mkdtemp(prefix="work-", dir=dest))
    try:
        part = tmp / "part.bundle"
        git("bundle", "create", str(part), "--all", cwd=mirror)
        git("bundle", "verify", str(part), cwd=mirror)
        clone = tmp / "restored.git"
        git("clone", "--quiet", "--mirror", str(part), str(clone))
        git("fsck", "--full", cwd=clone)
        if local_refs(clone) != wanted:
            raise Fail("restored refs differ from the source")
        files = inventory(clone, "refs/heads/main")
        if files != inventory(mirror, wanted["refs/heads/main"]):
            raise Fail("restored files differ from the source")
        jsonl, lines, hashed, bad = check_rows(clone, files)
        if bad:
            raise Fail(f"{bad} unreadable rows or wrong day hashes")
        if not hashed:
            raise Fail("no row with a day hash was found: nothing proves the ETF data")
        digest = hashlib.sha256(part.read_bytes()).hexdigest()
        size = part.stat().st_size
        manifest = "".join(f"{sha} {ref}\n" for ref, sha in sorted(wanted.items()))
        manifest += "".join(f"{sha} file:{name}\n" for name, sha in sorted(files.items()))
        (tmp / "manifest").write_text(f"{digest} {bundle.name}\n{manifest}", encoding="utf-8")
        # The bundle is renamed last: a final bundle always has its manifest.
        final_manifest = bundle.with_suffix(".manifest")
        os.replace(tmp / "manifest", final_manifest)
        try:
            os.replace(part, bundle)
        except BaseException:
            final_manifest.unlink(missing_ok=True)
            raise
    finally:
        remove(tmp)

    return f"""--- paste from here ---
Backup and restore test: PASS
Date (UTC): {now:%Y-%m-%d %H:%M}
Private main SHA: {wanted['refs/heads/main']}
Refs restored and matching: {len(wanted)} (none excluded)
Files on main matching: {len(files)}
bundle verify: OK; fsck: OK
Bundle: {size} bytes; SHA-256 {digest}
JSONL files: {jsonl}; rows: {lines}; rows with a day hash: {hashed}; rows with no content check: {lines - hashed}
Restore time: {time.monotonic() - start:.0f} s; temporary copy deleted
--- to here ---"""


def main():
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    try:
        print(backup(Path(sys.argv[1]).resolve(), URL))
    except Fail as e:
        sys.exit(f"Backup and restore test: FAIL: {e}")


if __name__ == "__main__":
    main()
