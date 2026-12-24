#!/usr/bin/env python3
"""Remove single Foufi records from every version in a local copy of the private store.

expired <repo> --now 2026-12-24T00:00:00Z     records first seen 170 days ago or earlier (run it weekly: the limit is 180)
takedown <repo> <video id> [<video id> ...]   every record of these videos, and block them

The tool never contacts a remote and never pushes: it refuses a copy that has a remote.
It needs a full clone with a clean working tree and every branch as a local branch.
Only the matching lines are removed; the other lines stay exactly the same. A takedown
also adds the video IDs to foufi/blocked_ids.txt in every commit, thus on every branch
and tag, so the collector does not store them again. If a line cannot be read, nothing is changed. Output: counts and commit IDs only.
On GitHub, old objects can stay until GitHub Support removes them (see the runbook).
"""
import argparse
import json
import os
import re
import shlex
import subprocess
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

MAX_AGE = timedelta(days=170)  # with a weekly run, no record stays longer than 177 days
DATA = re.compile(r"foufi/[^/]+\.jsonl")
BLOCKED = "foufi/blocked_ids.txt"
VIDEO_ID = re.compile(r"[A-Za-z0-9_-]+")


class Fail(Exception):
    pass


def git(repo, *args, data=None):
    r = subprocess.run(["git", "-C", str(repo), *args], input=data, capture_output=True,
                       env={**os.environ, "FILTER_BRANCH_SQUELCH_WARNING": "1"})
    if r.returncode:  # stderr is not shown: it could quote stored text
        raise Fail(f"git {args[0]} failed (exit {r.returncode})")
    return r.stdout


def utc(text):
    try:
        t = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except (AttributeError, ValueError):
        raise Fail("a timestamp is not valid") from None
    if t.tzinfo is None:
        raise Fail("a timestamp has no time zone")
    return t


def selected(line, now, ids):
    """True if this record must go. A line that cannot be read stops the run."""
    try:
        row = json.loads(line)
        video, seen = row["video_id"], row["first_seen_utc"]
    except (ValueError, KeyError, TypeError):
        raise Fail("a stored record cannot be read") from None
    seen = utc(seen)
    return video in ids if now is None else now - seen >= MAX_AGE


def split(data, now, ids):
    keep, drop = [], []
    for line in data.splitlines(keepends=True):
        (drop if line.strip() and selected(line, now, ids) else keep).append(line)
    return keep, drop


def stored(repo):
    """Content of each version of each data file, on every ref."""
    found = {}
    for commit in git(repo, "rev-list", "--all").decode().split():
        for entry in git(repo, "ls-tree", "-r", "-z", "--full-tree", commit).decode().split("\0"):
            if entry:
                meta, name = entry.split("\t", 1)
                if DATA.fullmatch(name):
                    found[meta.split()[2]] = None
                elif name.lower().endswith(".jsonl"):
                    raise Fail("a data file is outside foufi/")
    return {sha: git(repo, "cat-file", "blob", sha) for sha in found}


def objects(repo):
    """Content of every object that git still holds, reachable or not."""
    names = git(repo, "cat-file", "--batch-all-objects", "--batch-check=%(objectname) %(objecttype)")
    for line in names.decode().splitlines():
        sha, kind = line.split()
        if kind != "tree":
            yield git(repo, "cat-file", kind, sha)


def purge(repo, now=None, ids=()):
    repo, ids = Path(repo).resolve(), set(ids)
    if (now is None) != bool(ids):
        raise Fail("give a date or video IDs")
    if any(not VIDEO_ID.fullmatch(i) for i in ids):
        raise Fail("a video ID is not valid")
    if Path(git(repo, "rev-parse", "--show-toplevel").decode().strip()).resolve() != repo:
        raise Fail("not the top folder of a repository")
    if git(repo, "remote").strip():
        raise Fail("this copy has a remote: remove it first")
    if git(repo, "rev-parse", "--is-shallow-repository").strip() == b"true":
        raise Fail("this copy does not have the full history")
    if git(repo, "status", "--porcelain", "--ignored").strip():
        raise Fail("the working tree is not clean")
    if git(repo, "for-each-ref", "refs/stash", "refs/remotes", "refs/original", "refs/notes").strip():
        raise Fail("only branches and tags are supported")

    dropped, seen = set(), set()
    for data in stored(repo).values():  # reads every record before any change
        for line in split(data, now, ids)[1]:
            dropped.add(line.strip())
            seen.add(json.loads(line)["video_id"])
    if ids - seen:
        raise Fail(f"{len(ids - seen)} of the video IDs are not in the store: nothing changed")
    before = git(repo, "rev-parse", "HEAD").decode().strip()
    if dropped:
        rule = ["--now", now.isoformat()] if now else ["--ids", ",".join(sorted(ids))]
        # "strip" gets the files of one commit; =... keeps an ID that starts with "-" a value.
        command = [sys.executable, str(Path(__file__).resolve()), "strip", f"{rule[0]}={rule[1]}"]
        git(repo, "filter-branch", "--force", "--tree-filter", shlex.join(command),
            "--tag-name-filter", "cat", "--", "--all")
        for ref in git(repo, "for-each-ref", "--format=%(refname)", "refs/original/").decode().split():
            git(repo, "update-ref", "-d", ref)
    if ids:
        for ref in git(repo, "for-each-ref", "--format=%(refname)").decode().split():
            if ids - set(git(repo, "cat-file", "blob", f"{ref}:{BLOCKED}").decode().split()):
                raise Fail("a branch or tag does not block a removed video: do not use this copy")
    git(repo, "reflog", "expire", "--expire=now", "--all")
    git(repo, "gc", "--quiet", "--prune=now")
    git(repo, "fsck", "--full", "--strict")
    for data in objects(repo):
        if any(line in data for line in dropped):
            raise Fail("a removed record is still in the copy: do not use it")
    return {"records_removed": len(dropped), "videos": len(seen), "before": before,
            "after": git(repo, "rev-parse", "HEAD").decode().strip()}


def strip(now, ids):
    """Runs inside git filter-branch, in a checkout of one commit."""
    for path in Path("foufi").glob("*.jsonl"):
        keep, drop = split(path.read_bytes(), now, ids)
        if drop:
            if keep:
                path.write_bytes(b"".join(keep))
            else:
                path.unlink()
    if ids:
        path = Path(BLOCKED)
        path.parent.mkdir(exist_ok=True)
        listed = set(path.read_text(encoding="ascii").split()) if path.exists() else set()
        path.write_text("".join(f"{i}\n" for i in sorted(ids | listed)), encoding="ascii")


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="command", required=True)
    one = sub.add_parser("expired")
    one.add_argument("repo")
    one.add_argument("--now", required=True)
    two = sub.add_parser("takedown")
    two.add_argument("repo")
    two.add_argument("ids", nargs="+")
    three = sub.add_parser("strip")
    three.add_argument("--now")
    three.add_argument("--ids", default="")
    a = p.parse_args(argv)
    try:
        if a.command == "strip":
            strip(utc(a.now) if a.now else None, set(filter(None, a.ids.split(","))))
        elif a.command == "expired":
            now = utc(a.now)
            if now > datetime.now(timezone.utc) + timedelta(days=1):
                raise Fail("the date is in the future")
            print(json.dumps(purge(a.repo, now=now)))
        else:
            print(json.dumps(purge(a.repo, ids=a.ids)))
    except Fail as e:
        sys.exit(f"foufi_purge: FAIL: {e}")


if __name__ == "__main__":
    main()
