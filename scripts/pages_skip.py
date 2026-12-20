#!/usr/bin/env python3
"""Cloudflare Pages skip-marker helper (QUI-67). Standard library only.

Cloudflare's GitHub integration builds the head commit of every push to every
branch. A commit message that starts with MARKER makes it skip that build.
Previews must keep working for every push that can change the site, so the
marker is only ever correct when NO commit in the whole pushed range changes a
file under ``site/``. This module decides that from git, commit by commit,
and fails safe: any doubt means "touches site/", i.e. no marker.

Commands
  check          report the decision for a range; --strict exits 1 on misuse
                 (marker present although the range touches site/)
  ensure         local pre-push helper: add the marker to the head commit when
                 safe, or strip it when unsafe (--apply, otherwise dry run)
  paths-prefix   marker for a single API commit that writes the given paths
"""
from __future__ import annotations

import argparse
import os
import subprocess
import sys

MARKER = "[CF-Pages-Skip]"
SITE_PREFIX = "site/"
ZERO_SHA = "0" * 40
MAX_COMMITS = 500


class GitError(RuntimeError):
    pass


def git(args: list[str], cwd: str | None = None) -> str:
    try:
        out = subprocess.run(["git", "-c", "core.quotepath=off", *args], cwd=cwd,
                             capture_output=True, text=True, check=True)
    except (subprocess.CalledProcessError, OSError) as e:
        raise GitError(f"git {' '.join(args)} failed") from e
    return out.stdout


def has_marker(subject: str) -> bool:
    return subject.startswith(MARKER)


def with_marker(message: str) -> str:
    return message if has_marker(message) else f"{MARKER} {message}"


def without_marker(message: str) -> str:
    if has_marker(message):
        return message[len(MARKER):].lstrip(" ")
    return message


def touches_site(paths: list[str]) -> bool:
    return any(p.startswith(SITE_PREFIX) or p == SITE_PREFIX.rstrip("/") for p in paths)


def paths_prefix(paths: list[str]) -> str:
    """Prefix for one API commit that writes exactly these paths."""
    return "" if (not paths or touches_site(paths)) else MARKER + " "


def _files(sha: str, cwd: str | None) -> list[str]:
    # -m: a merge commit is diffed against EVERY parent, so a site change
    # brought in or resolved by a merge is never missed. This is deliberately
    # conservative: merging a branch that already differs under site/ counts as
    # touching site/ (no marker, the preview is kept).
    out = git(["diff-tree", "--root", "--no-commit-id", "--name-only", "-r", "-m", "-z", sha], cwd)
    return [p for p in out.split("\0") if p]


def resolve_base(base: str | None, head: str, cwd: str | None,
                 main_ref: str = "origin/main") -> str:
    """The commit the push started from; a new or unreachable base falls back
    to the merge-base with main."""
    if base and base != ZERO_SHA:
        try:
            return git(["rev-parse", "--verify", "--quiet", f"{base}^{{commit}}"], cwd).strip()
        except GitError:
            pass
    return git(["merge-base", main_ref, head], cwd).strip()


def analyse(base: str | None, head: str = "HEAD", cwd: str | None = None,
            main_ref: str = "origin/main") -> dict:
    """Decision for the push base..head. Never raises: on any failure the
    result is the safe one (site touched, no marker added)."""
    result = {"head": None, "base": None, "subject": "", "commits": 0, "site_commits": [],
              "net_site": False, "touches_site": True, "has_marker": False,
              "needs_marker": False, "misuse": False, "error": None}
    try:
        head_sha = git(["rev-parse", head], cwd).strip()
        b = resolve_base(base, head_sha, cwd, main_ref)
        shas = git(["rev-list", f"{b}..{head_sha}"], cwd).split()
        if len(shas) > MAX_COMMITS:
            raise GitError("range too large to inspect")
        subject = git(["log", "-1", "--format=%s", head_sha], cwd).strip()
        site_commits = [s[:7] for s in shas if touches_site(_files(s, cwd))]
        net = touches_site([p for p in git(["diff", "--name-only", "-z", b, head_sha], cwd).split("\0") if p])
        touches = bool(site_commits) or net
        marker = has_marker(subject)
        result.update(head=head_sha, base=b, subject=subject, commits=len(shas),
                      site_commits=site_commits, net_site=net, touches_site=touches,
                      has_marker=marker,
                      needs_marker=(not touches) and (not marker) and len(shas) > 0,
                      misuse=touches and marker)
    except GitError as e:
        result["error"] = str(e)
        result["touches_site"] = True
        result["needs_marker"] = False
        result["misuse"] = False  # unknown, not proven: do not fail a push on a tooling error
    return result


def _describe(r: dict) -> str:
    if r["error"]:
        return f"unable to inspect the push ({r['error']}); no marker is added (safe default)"
    state = "touches site/" if r["touches_site"] else "touches no site/ file"
    return (f"{r['commits']} commit(s) {r['base'][:7]}..{r['head'][:7]} {state}"
            f" (site commits: {', '.join(r['site_commits']) or 'none'}; net site diff: {r['net_site']});"
            f" head marker: {r['has_marker']}")


def cmd_check(a: argparse.Namespace) -> int:
    r = analyse(a.base, a.head, a.cwd, a.main_ref)
    print(_describe(r))
    if r["misuse"]:
        print(f"ERROR: the head commit starts with {MARKER} but this push changes site/; "
              "Cloudflare skipped the preview. Re-push the head commit without the marker.")
        return 1 if a.strict else 0
    if r["needs_marker"]:
        print(f"NOTICE: no site/ change in this push; the head commit could start with {MARKER}.")
    return 0


def cmd_ensure(a: argparse.Namespace) -> int:
    cwd = a.cwd
    base = a.base
    if base is None:
        branch = git(["rev-parse", "--abbrev-ref", "HEAD"], cwd).strip()
        remote = f"origin/{branch}"
        try:
            git(["rev-parse", "--verify", "--quiet", remote], cwd)
            base = remote
        except GitError:
            base = None
    r = analyse(base, "HEAD", cwd, a.main_ref)
    print(_describe(r))
    if r["error"] or r["commits"] == 0:
        return 0
    want = None
    if r["needs_marker"]:
        want = "add"
    elif r["misuse"]:
        want = "strip"
    if want is None:
        return 0
    print(f"{'would ' if not a.apply else ''}{want} the {MARKER} marker on the head commit")
    if not a.apply:
        return 0
    if subprocess.run(["git", "diff", "--cached", "--quiet"], cwd=cwd).returncode != 0:
        print("ERROR: staged changes present; commit or unstage them first (amend would include them).")
        return 2
    msg = git(["log", "-1", "--format=%B", "HEAD"], cwd).rstrip("\n")
    new = with_marker(msg) if want == "add" else without_marker(msg)
    # Keep the original committer: an amend must work where no identity is configured.
    env = dict(os.environ)
    for var, fmt in (("GIT_COMMITTER_NAME", "%cn"), ("GIT_COMMITTER_EMAIL", "%ce")):
        env.setdefault(var, git(["log", "-1", f"--format={fmt}", "HEAD"], cwd).strip())
    try:
        subprocess.run(["git", "commit", "--amend", "--allow-empty", "--only", "-F", "-"], cwd=cwd,
                       env=env, input=new + "\n", text=True, check=True, capture_output=True)
    except subprocess.CalledProcessError as e:
        print(f"ERROR: amend failed: {e.stderr.strip()[:300]}")
        return 3
    return 0


def cmd_paths(a: argparse.Namespace) -> int:
    sys.stdout.write(paths_prefix(a.paths))
    return 0


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--cwd", default=None)
    p.add_argument("--main-ref", default="origin/main")
    sub = p.add_subparsers(dest="cmd", required=True)
    c = sub.add_parser("check")
    c.add_argument("--base", default=None)
    c.add_argument("--head", default="HEAD")
    c.add_argument("--strict", action="store_true")
    c.set_defaults(fn=cmd_check)
    e = sub.add_parser("ensure")
    e.add_argument("--base", default=None)
    e.add_argument("--apply", action="store_true")
    e.set_defaults(fn=cmd_ensure)
    q = sub.add_parser("paths-prefix")
    q.add_argument("paths", nargs="*")
    q.set_defaults(fn=cmd_paths)
    return p


def main(argv: list[str] | None = None) -> int:
    a = build_parser().parse_args(argv)
    return a.fn(a)


if __name__ == "__main__":
    raise SystemExit(main())
