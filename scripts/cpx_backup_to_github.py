#!/usr/bin/env python3
"""Weekly backup of the private research store to a separate private repository.

make <empty folder>                 clone, check and restore-test (read key only)
publish <folder> [--takedown]       upload as a release, test it again, prune (write key only)

Each copy is one GitHub release, so an old copy can really be deleted. A copy is
published only after the uploaded file is downloaded and restored. Older copies are
pruned only after that: 4 weekly and 6 monthly, none over 180 days. --takedown
deletes every older copy. The log shows no data and no file names; the full report
is in the private release. The copies are not encrypted, like the store itself.
"""
import hashlib
import json
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import cpx_private_backup as b  # noqa: E402

REPO = "quiquandon-oss/CryptoPredictX-backup"
MAX_BYTES = 1_900_000_000  # GitHub accepts release files under 2 GiB


def gh(*args):
    r = subprocess.run(["gh", *args], capture_output=True, text=True)
    if r.returncode:
        raise b.Fail(f"gh {' '.join(args[:2])} failed (exit {r.returncode})")
    return r.stdout


def make(dest, url=b.URL):
    if any(dest.iterdir()):
        raise b.Fail("folder is not empty")
    work = dest / "work"
    work.mkdir()
    try:
        report = b.run(work, url, work / "new.git", False)
        bundle, = b.copies(work)
        if bundle.stat().st_size > MAX_BYTES:
            raise b.Fail("backup is too large for one release file")
        for path in (bundle, bundle.with_suffix(".manifest")):
            path.rename(dest / path.name)
    finally:
        b.remove(work)
    (dest / "report.txt").write_text(report, encoding="utf-8")


def restore_test(folder, name):
    """Restore the copy that GitHub returned and compare it with its manifest."""
    bundle = folder / f"{name}.bundle"
    first, *rest = (folder / f"{name}.manifest").read_text(encoding="utf-8").splitlines()
    if first.split(" ")[0] != hashlib.sha256(bundle.read_bytes()).hexdigest():
        raise b.Fail("downloaded copy differs from the manifest")
    clone = folder / "restored.git"
    b.git("clone", "--quiet", "--mirror", str(bundle), str(clone))
    b.git("fsck", "--full", cwd=clone)
    refs = dict(reversed(line.split(" ", 1)) for line in rest if " file:" not in line)
    if not refs or b.local_refs(clone) != refs:
        raise b.Fail("restored refs differ from the manifest")


def releases():
    pages = json.loads(gh("api", "--paginate", "--slurp", f"repos/{REPO}/releases?per_page=100"))
    return {r["tag_name"]: r for page in pages for r in page}


def drop(tag, release):
    # A draft has no tag yet, so there is no tag to delete.
    gh("release", "delete", tag, "--repo", REPO, "--yes", *([] if release["draft"] else ["--cleanup-tag"]))


def is_copy(tag):
    try:
        b.stamp(Path(f"{tag}.bundle"))
        return True
    except ValueError:
        return False


def publish(dest, takedown=False):
    if json.loads(gh("api", f"repos/{REPO}")).get("private") is not True:
        raise b.Fail("the backup repository is not private: nothing uploaded")
    bundle, = b.copies(dest)
    name = bundle.stem
    if name in releases():
        raise b.Fail("a copy with this name exists")
    check = dest / "check"
    check.mkdir()
    try:
        gh("release", "create", name, str(bundle), str(bundle.with_suffix(".manifest")),
           "--repo", REPO, "--draft", "--title", name, "--notes-file", str(dest / "report.txt"))
        gh("release", "download", name, "--repo", REPO, "--dir", str(check))
        if (check / f"{name}.manifest").read_bytes() != bundle.with_suffix(".manifest").read_bytes():
            raise b.Fail("downloaded manifest differs")
        restore_test(check, name)
        gh("release", "edit", name, "--repo", REPO, "--draft=false")
        found = releases()
        if name not in found or found[name]["draft"]:
            raise b.Fail("the new copy is not published")
    except BaseException:
        try:
            draft = releases().get(name)
            if draft:
                drop(name, draft)
        except b.Fail:
            print("NOTE: the failed copy could not be removed; the next good run removes it.")
        raise
    finally:
        b.remove(check)
    done = {t for t, r in found.items() if is_copy(t) and not r["draft"]}
    now = datetime.now(timezone.utc)
    keep = {name} if takedown else {p.stem for p in b.kept([Path(f"{t}.bundle") for t in done], now)} | {name}
    old = sorted(t for t in found if is_copy(t) and t not in keep)
    for tag in old:
        drop(tag, found[tag])
    return len(keep), len(old)


def main():
    args = [a for a in sys.argv[1:] if a != "--takedown"]
    if len(args) != 2 or args[0] not in ("make", "publish"):
        sys.exit(__doc__)
    try:
        if args[0] == "make":
            make(Path(args[1]))
            print("Backup made and restore-tested: PASS")
        else:
            kept, deleted = publish(Path(args[1]), "--takedown" in sys.argv)
            print(f"Uploaded copy restore-tested: PASS; copies kept: {kept}; deleted: {deleted}")
    except b.Fail as e:
        # git and content messages can hold names from the private store: keep them out of the log.
        text = str(e) if not str(e).startswith("git ") else str(e).split(":")[0] + " failed"
        sys.exit(f"::error::Backup FAIL: {text}")


if __name__ == "__main__":
    main()
