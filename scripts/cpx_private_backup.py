#!/usr/bin/env python3
"""Back up the private research store to an encrypted disk and test the restore.

Usage: python3 cpx_backup.py <existing folder on the encrypted disk> [--takedown]
Old copies are deleted only after a new backup passes: the newest of each of the
last 4 weeks and 6 months is kept, nothing older than 180 days.
Every run clones into a temporary folder. The mirror is replaced only after the new
backup passes, so a failed run changes nothing earlier.
--takedown (after a record was removed from the source): also delete every earlier
copy after the new backup passes. You must run it within 7 days; the script cannot
know when a record was removed, so it does not enforce that limit.
Every file version on every ref must be a JSONL file of daily rows, a code or document
file, a Python cache file (1 MB or less, does not name Foufi), or another text file of
10 MB or less; anything else is a FAIL, reported by type, size and reason, without its
name. A row with a wrong day hash
is a FAIL. An older row that has no stored day hash is accepted and counted: git still
proves that it is copied exactly, but nothing proves the row itself.
Code and document files are searched for the Foufi channel and feed only: this does not
prove they hold no other restricted text. Other text files must not name Foufi at all.
Two Foufi documents (ALLOWED_DOCS) are accepted by exact path and exact version only.
Commit and tag messages are not checked.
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
# Owner decisions, 23 and 24 Dec 2026: only these two documents may be copied, and only
# these versions (git blob ids). The first two of each were read by the builder; the
# others exist only in the private store and were approved by the owner (proposal 18).
ALLOWED_DOCS = {
    "docs/foufi-legal-review.md": (
        "61d9f87c2a89356ecc48b8d8a3e1c37efd766d92", "720c673265f8aec05c4df390ecc867ed72d3c86d",
        "420e8febc693eefc916e87b1fe3362cdd74757e3", "4e2d1aee855e8e1261bd1da1bcaec2692fec7af2",
        "9fc709891e92904a87c1e995a8430ce440e5b78a"),
    "docs/foufi-takedown-runbook.md": (
        "b27537bd0e2c4158ac4ba3674a9b6d2b1aa577dc", "2ccb67b3c0d0ce500d0afaeb97ef772b36478fca",
        "4db69ae6c67aa335f67bd34410765a8b4329750b"),
}
MIN_FREE = 2 * 1024**3
MAX_AGE_DAYS = 180
CODE_SUFFIXES = (".py", ".md", ".yml", ".yaml")  # compared by hash, scanned, not parsed
CODE_NAMES = (".gitignore", ".gitattributes", "LICENSE")
MAX_TEXT = 10 * 1024**2  # largest other text file
MAX_CACHE = 1024**2  # largest Python cache file
# Version number in the cache file header -> layout of its code objects: "i" is a 4-byte
# number, "b" bytes, "s" text, "t" a tuple, "n" a tuple of text. Python 3.8, 3.9, 3.10, then 3.11, 3.12, 3.13, 3.14.
CACHE_VERSIONS = {**dict.fromkeys((3413, 3425, 3439), "iiiiii" + "btnnnnss" + "ib"),
                  **dict.fromkeys((3495, 3531, 3571, 3627), "iiiii" + "btnnbsss" + "ibb")}
# The only file types that a public log may show; any other type is shown as "other".
SHOWN_TYPES = ("bin", "cfg", "csv", "db", "gz", "html", "ini", "ipynb", "json", "lock", "parquet", "pdf", "pkl",
               "png", "pyc", "sh", "sqlite", "toml", "tsv", "txt", "xlsx", "xml", "zip")
MARKS = (b"ucfcmwyqt_oebvot4ckq42lq", b"youtube.com/feeds")  # Foufi channel and feed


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


def blobs(repo):
    """(sha, path) of every file version reachable from any ref."""
    found = set()
    for commit in git("rev-list", "--all", cwd=repo).splitlines():
        tree = git("ls-tree", "-r", "-z", "--full-tree", commit, cwd=repo, binary=True)
        for entry in tree.decode().split("\0"):
            if entry:
                meta, name = entry.split("\t", 1)
                found.add((meta.split()[2], name))
    # A ref can point straight at a tree or a blob: rev-list does not list those files.
    listed = {sha for sha, _ in found}
    for line in git("rev-list", "--objects", "--all", cwd=repo).splitlines():
        sha, _, name = line.partition(" ")
        if sha not in listed and git("cat-file", "-t", sha, cwd=repo) == "blob":
            found.add((sha, name))
    return sorted(found)


def not_allowed(name):
    return EXCLUDED in name.lower() and name not in ALLOWED_DOCS


def is_cached_code(data):
    """The whole file is a Python cache: known version, valid header, then exactly one code object.

    The structure is read here, because marshal.loads is not safe for unknown data and
    reads only the format of the Python version that runs it.
    """
    layout = CACHE_VERSIONS.get(int.from_bytes(data[:2], "little"))
    if (not layout or data[2:4] != b"\r\n" or int.from_bytes(data[4:8], "little") not in (0, 1, 3)
            or data[16:17] not in (b"c", b"\xe3")):
        return False
    pos = 16

    def number(size):
        return int.from_bytes(skip(size), "little")

    def skip(size):
        nonlocal pos
        if pos + size > len(data):
            raise ValueError
        pos += size
        return data[pos - size:pos]

    refs = []  # what each referable object is; None while it is still being read

    def item(depth):
        """Read one object. Return its type letter as in CACHE_VERSIONS (or "?") and its bytes or length."""
        if depth > 100:
            raise ValueError
        mark = number(1)
        kind = chr(mark & 0x7F)
        if mark & 0x80:  # this object can be used again
            if kind in "NTF.Sr":
                raise ValueError
            slot = len(refs)
            refs.append(None)
        if kind == "r":
            index = number(4)
            if index >= len(refs) or refs[index] is None:
                raise ValueError
            return refs[index]
        found = ("?", 0)
        if kind in "iyg":  # number, complex, float
            skip({"i": 4, "y": 16, "g": 8}[kind])
        elif kind == "l":  # large number: count with a sign, then 15 bits in each 2 bytes
            digits = [number(2) for _ in range(abs(int.from_bytes(skip(4), "little", signed=True)))]
            if not digits or not digits[-1] or max(digits) > 0x7FFF:
                raise ValueError
        elif kind == "s":
            found = ("b", skip(number(4)))
        elif kind in "utaAzZ":  # text; UnicodeDecodeError is a ValueError
            text = skip(number(1 if kind in "zZ" else 4))
            found = ("s", len(text.decode(*(("utf-8", "surrogatepass") if kind in "ut" else ("ascii",)))))
        elif kind in ")(>:":  # tuples, fixed set, slice; a list or a dictionary is never in a code object
            parts = [item(depth + 1)[0] for _ in range(3 if kind == ":" else number(1 if kind == ")" else 4))]
            if kind in ")(":
                found = ("n" if all(part == "s" for part in parts) else "t", len(parts))
        elif kind == "c":
            code(depth)
        elif kind not in "NTF.S":
            raise ValueError
        if mark & 0x80:
            refs[slot] = found
        return found

    def code(depth):
        """Read the fields of one code object. Each must have the type that Python writes there."""
        numbers, objects = [], []
        for field in layout:
            if field == "i":
                numbers.append(int.from_bytes(skip(4), "little", signed=True))
                continue
            found, value = item(depth + 1)
            if found != field and (field, found) != ("t", "n"):  # a tuple of text is also a tuple
                raise ValueError
            objects.append(value)
        # The same rules as Python: instructions are 2 bytes each, each local variable has
        # one kind, and the arguments are the first local variables.
        *counts, _ = numbers  # the last number is the first line
        arguments, position_only, keyword_only, flags = *counts[:3], counts[-1]
        variables = objects[3]
        if layout.endswith("ibb"):  # Python 3.11 and later: all variables in one list, with their kinds
            if len(objects[4]) != variables:
                raise ValueError
            variables = sum(1 for kind in objects[4] if kind & 0x20)
        if (min(counts) < 0 or position_only > arguments or not objects[0] or len(objects[0]) % 2
                or arguments + keyword_only + bool(flags & 4) + bool(flags & 8) > variables):
            raise ValueError

    try:
        item(0)
    except ValueError:
        return False
    return pos == len(data)


def cache_refusal(name, data):
    """Why a .pyc file is refused, or None. It is never treated as ordinary text."""
    folder, _, file = name.rpartition("/")
    if folder.rpartition("/")[2] != "__pycache__" or not file.endswith(".pyc"):
        return "Python cache file outside __pycache__"
    if len(data) > MAX_CACHE:
        return "Python cache file larger than 1 MB"
    if not is_cached_code(data):
        return "Python cache file with an unknown header or structure"
    # Text in these files is not compressed, so the same search finds it.
    return "names Foufi" if EXCLUDED.encode() in data.lower() else None


def refusal(name, data):
    """Why another file is refused, or None if it can be copied."""
    reasons = []
    if not name:
        reasons.append("no path")
    if len(data) > MAX_TEXT:  # do not decode or search a very large file
        return " and ".join([*reasons, "larger than 10 MB"])
    if name.lower().endswith(".pyc"):
        return cache_refusal(name, data)
    try:
        data.decode("utf-8")
        text = b"\0" not in data
    except UnicodeDecodeError:
        text = False
    if not text:
        reasons.append("not plain text")
    if EXCLUDED.encode() in data.lower():
        reasons.append("names Foufi")
    return " and ".join(reasons) or None


def shown_type(name):
    kind = name.rsplit("/", 1)[-1].rpartition(".")[2].lower()
    return kind if "." in name.rsplit("/", 1)[-1] and kind in SHOWN_TYPES else "other"


def check_content(repo, problems=()):
    """Check every file version. A failure lists all the problems, not only the first."""
    files = lines = hashed = legacy = unhashed = unreadable = wrong = restricted = texts = 0
    others, unknown = set(), []
    problems = list(problems)
    found = blobs(repo)
    # Path and git id only, no text: the owner can then check these versions.
    unread = [f"{name} {sha}" for sha, name in found if name in ALLOWED_DOCS and sha not in ALLOWED_DOCS[name]]
    if unread:
        problems.append("Foufi document version not reviewed: " + "; ".join(unread))
    for sha, name in found:
        data = git("cat-file", "blob", sha, cwd=repo, binary=True)
        low = data.lower()
        rows = name.endswith(".jsonl")
        if not_allowed(name) or any(mark in low for mark in MARKS) or (rows and EXCLUDED.encode() in low):
            restricted += 1
        if name.endswith(CODE_SUFFIXES) or name.rsplit("/", 1)[-1] in CODE_NAMES:
            texts += 1
            continue
        if not rows:
            reason = refusal(name, data)
            if reason:
                unknown.append(f"{shown_type(name)}, {len(data)} bytes, {reason}")
            else:
                others.add(name)
            continue
        files += 1
        for line in data.splitlines():
            if not line.strip():
                continue
            lines += 1
            try:
                row = json.loads(line)
            except ValueError:
                unreadable += 1
                continue
            raw = row.get("raw_response") if isinstance(row, dict) else None
            if isinstance(raw, dict) and "days" in raw:
                if row.get("days_sha256") is None:  # written before the collector stored it
                    legacy += 1
                    continue
                hashed += 1
                canon = json.dumps(raw["days"], sort_keys=True, separators=(",", ":"))
                if hashlib.sha256(canon.encode()).hexdigest() != row.get("days_sha256"):
                    wrong += 1
            else:
                unhashed += 1
    # Counts only: the log can be public.
    if restricted:
        problems.append(f"Foufi content found in {restricted} file versions: out of backup scope")
    if unreadable or wrong:
        problems.append(f"{unreadable} unreadable rows and {wrong} wrong day hashes")
    if not hashed:
        problems.append("no row with a day hash was found: nothing proves the ETF data")
    if unhashed or unknown:
        detail = f": {'; '.join(sorted(unknown)[:20])}" if unknown else ""
        problems.append(f"cannot check {unhashed} rows and {len(unknown)} other files{detail}")
    if problems:
        raise Fail(" | ".join(problems))
    return files, lines, hashed, legacy, texts, sorted(others)


def stamp(path):
    return datetime.strptime(path.stem, "cpx-%Y%m%dT%H%M%SZ").replace(tzinfo=timezone.utc)


def kept(bundles, now):
    """The newest copy of each of the last 4 weeks and 6 months, none over 180 days."""
    weeks, months, keep = [], [], set()
    for path in sorted(bundles, key=stamp, reverse=True):
        t = stamp(path)
        if t > now:  # wrong clock: never delete, never let it use up a slot
            keep.add(path)
            continue
        if (now - t).days >= MAX_AGE_DAYS:
            continue
        for seen, limit, period in ((weeks, 4, t.isocalendar()[:2]), (months, 6, (t.year, t.month))):
            if period not in seen and len(seen) < limit:
                seen.append(period)
                keep.add(path)
    return keep


def copies(dest):
    return list(dest.glob("cpx-????????T??????Z.bundle"))


def delete(bundle):
    bundle.unlink()
    bundle.with_suffix(".manifest").unlink(missing_ok=True)


def swap_mirror(new, old, previous, wanted):
    """Put new in place of old; on any failure old comes back.

    While `previous` exists the swap is not committed. The commit is one rename,
    so `previous` is never a half-deleted copy.
    """
    if previous.exists():
        raise Fail("an unfinished mirror swap is present; run again")
    had = old.exists()
    if had:
        os.replace(old, previous)
    try:
        os.replace(new, old)
        if local_refs(old) != wanted:
            raise Fail("new mirror does not match the source")
    except BaseException:
        if had:
            remove(old)
            os.replace(previous, old)
        raise
    if had:
        discard = previous.with_name("mirror.discard")
        remove(discard)
        os.replace(previous, discard)
        remove(discard)


def backup(dest, url, takedown=False):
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

    mirror, previous = dest / "mirror.git", dest / "mirror.previous"
    if previous.exists():  # stopped before the new mirror was verified: old one wins
        remove(mirror)
        os.replace(previous, mirror)
        print("NOTE: an unfinished run was rolled back. If it was a takedown, run --takedown again.")
    remove(dest / "mirror.discard")
    if mirror.exists() and git("config", "--get", "remote.origin.url", cwd=mirror) != url:
        raise Fail("existing mirror.git points to another repository")
    # Fresh mirror beside the old one: the old one goes only after the new backup passes.
    build = Path(tempfile.mkdtemp(prefix="work-", dir=dest))
    try:
        return run(dest, url, build / "mirror.git", takedown)
    finally:
        remove(build)


def run(dest, url, mirror, takedown):
    git("clone", "--quiet", "--mirror", "--no-local", url, str(mirror))
    wanted = remote_refs(url)
    if "refs/heads/main" not in wanted:
        raise Fail("source has no main branch")
    if local_refs(mirror) != wanted:
        raise Fail("source changed during the run: run again")
    history = git("log", "--all", "--name-only", "--pretty=format:", cwd=mirror)
    paths = sum(not_allowed(name) for name in set(history.splitlines()))
    refs = sum(EXCLUDED in ref.lower() for ref in wanted)
    if paths or refs:  # counts only: the log can be public
        check_content(mirror, [  # always fails: the list is not empty
            f"Foufi path or ref found ({paths} files, {refs} branches or tags): out of backup scope; "
            "no bundle made, earlier copies unchanged"])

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
        jsonl, lines, hashed, legacy, texts, others = check_content(clone)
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

    try:
        swap_mirror(mirror, dest / "mirror.git", dest / "mirror.previous", wanted)
    except BaseException:
        delete(bundle)  # a failed run leaves no new copy that looks complete
        raise
    keep = {bundle} if takedown else kept(copies(dest), now) | {bundle}
    old = [p for p in copies(dest) if p not in keep]
    for path in old:
        delete(path)

    return f"""--- paste from here ---
Backup and restore test: PASS
Date (UTC): {now:%Y-%m-%d %H:%M}
Private main SHA: {wanted['refs/heads/main']}
Refs restored and matching: {len(wanted)} (none excluded)
Files on main matching: {len(files)}
bundle verify: OK; fsck: OK
Bundle: {size} bytes; SHA-256 {digest}
All refs checked. JSONL file versions: {jsonl}; rows: {lines}; with a correct day hash: {hashed}; older rows with no stored day hash: {legacy}
Code and document versions, searched for Foufi marks only: {texts}
Other checked files: {len(others)} ({", ".join(others) or "none"})
Earlier copies deleted: {len(old)}; copies kept: {len(copies(dest))}
Restore time: {time.monotonic() - start:.0f} s; temporary copy deleted
--- to here ---"""


def main():
    args = [a for a in sys.argv[1:] if a != "--takedown"]
    if len(args) != 1:
        sys.exit(__doc__)
    try:
        print(backup(Path(args[0]).resolve(), URL, "--takedown" in sys.argv))
    except Fail as e:
        sys.exit(f"Backup and restore test: FAIL: {e}")


if __name__ == "__main__":
    main()
