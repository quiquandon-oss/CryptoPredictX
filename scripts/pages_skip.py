#!/usr/bin/env python3
"""Cloudflare Pages skip-marker helper (QUI-67). Standard library only.

Cloudflare's GitHub integration builds the head commit of every push to every
branch. A commit message that starts with MARKER makes it skip that build.
Previews must keep working for every push that can change the site, so the
marker is only ever correct when NO commit in the whole pushed range changes a
file under ``site/``. This module decides that from git, commit by commit,
and fails safe: any doubt means "touches site/", i.e. no marker.

Where the marker is allowed (enforced paths only)
  1. The automated ledger push in collect.yml (the ledger branch has no site/).
  2. git pushes made with the pre-push hook installed (.githooks/pre-push): the
     hook REFUSES, before anything reaches Cloudflare, a push whose head commit
     carries the marker while any commit in the pushed range changes site/.
Everything else (API commits, web-UI merges, pushes without the hook) must stay
unmarked, so its preview is built. pages-guard.yml only detects a mistake after
Cloudflare has already skipped the build; it cannot undo that.

Commands
  check      report the decision for a range; --strict exits 1 on misuse
  ensure     add the marker to the head commit when safe, strip it when unsafe
             (--apply, otherwise dry run)
  pre-push   git pre-push hook entry point (reads the ref list on stdin)
  ledger-safe  exit 0 only if the COMPLETE range about to be pushed to the ledger
             (remote base SHA .. HEAD, every commit, merges against every parent, the
             net diff, plus the staged paths) has no path under site/. The base must
             be an ancestor of HEAD and the range small enough to inspect; any doubt or
             error exits non-zero. Used by collect.yml before it adds the marker.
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
              "needs_marker": False, "misuse": False, "unverified_marker": False,
              "error": None}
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
        result["misuse"] = False
        # A marker we cannot verify is treated as a violation by the strict guard and the hook.
        try:
            result["unverified_marker"] = has_marker(git(["log", "-1", "--format=%s", head], cwd).strip())
        except GitError:
            result["unverified_marker"] = False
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
              "Cloudflare has already skipped the preview and this check cannot restore it. "
              "Re-push the head commit without the marker.")
        return 1 if a.strict else 0
    if r["unverified_marker"]:
        print(f"ERROR: the head commit starts with {MARKER} but the push could not be inspected; "
              "a marker that cannot be verified is treated as a violation.")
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


def cmd_ledger_safe(a: argparse.Namespace) -> int:
    def fail(why: str, code: int = 1) -> int:
        print(f"ledger-safe: {why}", file=sys.stderr)
        return code
    try:
        base = git(["rev-parse", "--verify", "--quiet", f"{a.base}^{{commit}}"], a.cwd).strip()
        head = git(["rev-parse", "HEAD"], a.cwd).strip()
        anc = subprocess.run(["git", "merge-base", "--is-ancestor", base, head], cwd=a.cwd, capture_output=True)
        if anc.returncode != 0:
            return fail("the remote base is not an ancestor of HEAD (diverged or unknown)")
        shas = git(["rev-list", f"{base}..{head}"], a.cwd).split()
        if len(shas) > MAX_COMMITS:
            return fail("range too large to inspect")
        bad = [s[:7] for s in shas if touches_site(_files(s, a.cwd))]
        if bad:
            return fail(f"commit(s) in the range change site/: {', '.join(bad)}")
        if touches_site([p for p in git(["diff", "--name-only", "-z", base, head], a.cwd).split("\0") if p]):
            return fail("the net diff of the range changes site/")
        if touches_site([p for p in git(["diff", "--cached", "--name-only", "-z"], a.cwd).split("\0") if p]):
            return fail("a staged path is under site/")
    except GitError as e:
        return fail(f"cannot inspect the range ({e})", 2)
    return 0


def cmd_pre_push(a: argparse.Namespace) -> int:
    """git pre-push hook: stdin lines are '<local ref> <local sha> <remote ref> <remote sha>'."""
    blocked = 0
    for line in sys.stdin:
        parts = line.split()
        if len(parts) != 4:
            continue
        _lref, lsha, rref, rsha = parts
        if lsha == ZERO_SHA or not rref.startswith("refs/heads/") or rref == "refs/heads/ledger":
            continue
        r = analyse(rsha, lsha, a.cwd, a.main_ref)
        if r["misuse"] or r["unverified_marker"]:
            blocked += 1
            why = ("changes site/ in the pushed range" if r["misuse"] else "could not be inspected")
            print(f"pages-skip: push of {rref} REFUSED: the head commit starts with {MARKER} but the push {why}.\n"
                  f"  {_describe(r)}\n"
                  "  Remove the marker (python3 scripts/pages_skip.py ensure --apply) and push again, "
                  "so Cloudflare builds the preview.", file=sys.stderr)
    return 1 if blocked else 0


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
    ls = sub.add_parser("ledger-safe")
    ls.add_argument("--base", required=True)
    ls.set_defaults(fn=cmd_ledger_safe)
    h = sub.add_parser("pre-push")
    h.add_argument("remote", nargs="*")
    h.set_defaults(fn=cmd_pre_push)
    return p


def main(argv: list[str] | None = None) -> int:
    a = build_parser().parse_args(argv)
    return a.fn(a)


if __name__ == "__main__":
    raise SystemExit(main())
