"""Tests for scripts/pages_skip.py: the Pages skip marker may only be used when
no commit in the whole pushed range changes site/ (QUI-67)."""
import os
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scripts"))
import pages_skip as ps  # noqa: E402

M = ps.MARKER


def run(cwd, *args, **kw):
    env = {**os.environ, "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@x", "GIT_COMMITTER_NAME": "t",
           "GIT_COMMITTER_EMAIL": "t@x"}
    return subprocess.run(["git", *args], cwd=cwd, env=env, check=True, capture_output=True, text=True, **kw).stdout


class Repo(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.d = self.tmp.name
        run(self.d, "init", "-q", "-b", "main")
        self.write("site/index.html", "v1")
        self.write("README.md", "r1")
        run(self.d, "add", "-A")
        run(self.d, "commit", "-q", "-m", "init")
        # a fake remote-tracking ref for main
        run(self.d, "update-ref", "refs/remotes/origin/main", "HEAD")
        run(self.d, "checkout", "-q", "-b", "feat")

    def tearDown(self):
        self.tmp.cleanup()

    def write(self, path, text):
        full = os.path.join(self.d, path)
        os.makedirs(os.path.dirname(full), exist_ok=True)
        with open(full, "w") as f:
            f.write(text)

    def commit(self, path, text, msg):
        self.write(path, text)
        run(self.d, "add", "-A")
        run(self.d, "commit", "-q", "-m", msg)
        return run(self.d, "rev-parse", "HEAD").strip()

    def subject(self):
        return run(self.d, "log", "-1", "--format=%s").strip()


class AnalyseTests(Repo):
    def test_non_site_range_needs_marker(self):
        self.commit("models/a.py", "1", "work")
        r = ps.analyse(None, "HEAD", self.d)
        self.assertFalse(r["touches_site"])
        self.assertTrue(r["needs_marker"])
        self.assertFalse(r["misuse"])

    def test_site_change_in_the_middle_of_the_range_blocks_the_marker(self):
        self.commit("models/a.py", "1", "first")
        self.commit("site/index.html", "v2", "ui")
        self.commit("models/b.py", "2", "last, no site change")
        r = ps.analyse(None, "HEAD", self.d)
        self.assertTrue(r["touches_site"])
        self.assertFalse(r["needs_marker"])
        self.assertEqual(len(r["site_commits"]), 1)

    def test_marker_with_site_change_is_misuse(self):
        self.commit("site/index.html", "v2", f"{M} ui")
        r = ps.analyse(None, "HEAD", self.d)
        self.assertTrue(r["misuse"])

    def test_marker_without_site_change_is_fine(self):
        self.commit("models/a.py", "1", f"{M} work")
        r = ps.analyse(None, "HEAD", self.d)
        self.assertFalse(r["misuse"])
        self.assertFalse(r["needs_marker"])

    def test_only_the_prefix_counts_as_a_marker(self):
        self.commit("models/a.py", "1", f"work {M}")
        r = ps.analyse(None, "HEAD", self.d)
        self.assertFalse(r["has_marker"])
        self.assertTrue(r["needs_marker"])

    def test_explicit_base_uses_only_the_pushed_commits(self):
        self.commit("site/index.html", "v2", "ui, already pushed")
        pushed = run(self.d, "rev-parse", "HEAD").strip()
        self.commit("models/a.py", "1", "new work")
        r = ps.analyse(pushed, "HEAD", self.d)
        self.assertFalse(r["touches_site"])
        self.assertEqual(r["commits"], 1)

    def test_zero_base_falls_back_to_merge_base_with_main(self):
        self.commit("site/index.html", "v2", "ui")
        r = ps.analyse(ps.ZERO_SHA, "HEAD", self.d)
        self.assertTrue(r["touches_site"])

    def test_unknown_base_falls_back_to_merge_base(self):
        self.commit("models/a.py", "1", "work")
        r = ps.analyse("1" * 40, "HEAD", self.d)
        self.assertIsNone(r["error"])
        self.assertFalse(r["touches_site"])

    def test_merge_commit_bringing_a_site_change_blocks_the_marker(self):
        self.commit("models/a.py", "1", "feature work")
        run(self.d, "checkout", "-q", "main")
        self.commit("site/index.html", "v2", "ui on main")
        run(self.d, "checkout", "-q", "feat")
        run(self.d, "merge", "-q", "--no-ff", "-m", "merge main", "main")
        r = ps.analyse(None, "HEAD", self.d, main_ref="refs/remotes/origin/main")
        self.assertTrue(r["touches_site"])
        self.assertFalse(r["needs_marker"])

    def test_tooling_error_is_safe_and_never_fails_a_push(self):
        r = ps.analyse(None, "no-such-ref", self.d)
        self.assertIsNotNone(r["error"])
        self.assertTrue(r["touches_site"])
        self.assertFalse(r["needs_marker"])
        self.assertFalse(r["misuse"])

    def test_empty_range_needs_nothing(self):
        r = ps.analyse("HEAD", "HEAD", self.d)
        self.assertEqual(r["commits"], 0)
        self.assertFalse(r["needs_marker"])


class EnsureTests(Repo):
    def ensure(self, *extra):
        # No identity in the environment, like a CI runner.
        env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
        env.update(HOME=self.d, GIT_CONFIG_NOSYSTEM="1")
        return subprocess.run([sys.executable, "-I", os.path.join(os.path.dirname(__file__), "..", "scripts", "pages_skip.py"),
                               "--cwd", self.d, "ensure", *extra], capture_output=True, text=True, env=env)

    def test_dry_run_changes_nothing(self):
        self.commit("models/a.py", "1", "work")
        before = run(self.d, "rev-parse", "HEAD")
        r = self.ensure()
        self.assertEqual(r.returncode, 0)
        self.assertIn("would add", r.stdout)
        self.assertEqual(before, run(self.d, "rev-parse", "HEAD"))

    def test_apply_adds_the_prefix_and_keeps_the_body(self):
        self.write("models/a.py", "1")
        run(self.d, "add", "-A")
        run(self.d, "commit", "-q", "-m", "work", "-m", "body line")
        self.assertEqual(self.ensure("--apply").returncode, 0)
        self.assertEqual(self.subject(), f"{M} work")
        self.assertIn("body line", run(self.d, "log", "-1", "--format=%b"))

    def test_apply_is_idempotent(self):
        self.commit("models/a.py", "1", "work")
        self.ensure("--apply")
        h = run(self.d, "rev-parse", "HEAD")
        self.ensure("--apply")
        self.assertEqual(h, run(self.d, "rev-parse", "HEAD"))

    def test_apply_strips_the_marker_when_the_push_changes_site(self):
        self.commit("site/index.html", "v2", f"{M} ui")
        self.assertEqual(self.ensure("--apply").returncode, 0)
        self.assertEqual(self.subject(), "ui")

    def test_apply_never_marks_a_multi_commit_push_with_a_site_change(self):
        self.commit("site/index.html", "v2", "ui")
        self.commit("models/a.py", "1", "work")
        self.ensure("--apply")
        self.assertEqual(self.subject(), "work")

    def test_apply_refuses_with_staged_changes(self):
        self.commit("models/a.py", "1", "work")
        self.write("models/b.py", "2")
        run(self.d, "add", "-A")
        r = self.ensure("--apply")
        self.assertEqual(r.returncode, 2)
        self.assertEqual(self.subject(), "work")


class WorkflowTests(unittest.TestCase):
    """The guard workflow's command line must be accepted by the real parser
    (a live run once failed on option order). Standard library only: the CI
    step that runs this module has no PyYAML."""

    @staticmethod
    def text():
        with open(os.path.join(os.path.dirname(__file__), "..", ".github", "workflows", "pages-guard.yml")) as f:
            return f.read()

    def test_guard_command_parses(self):
        import re
        import shlex
        runs = re.findall(r"^\s+run: (.+)$", self.text(), re.M)
        self.assertEqual(len(runs), 1)
        line = runs[0].replace('"$BASE"', "0" * 40).replace('"$HEAD_SHA"', "abc")
        argv = shlex.split(line)
        self.assertEqual(argv[:2], ["python3", "scripts/pages_skip.py"])
        args = ps.build_parser().parse_args(argv[2:])
        self.assertEqual(args.cmd, "check")
        self.assertTrue(args.strict)
        self.assertEqual(args.main_ref, "origin/main")
        self.assertEqual(args.base, "0" * 40)

    def test_guard_has_read_only_permissions_and_ignores_ledger(self):
        t = self.text()
        self.assertIn("permissions:\n  contents: read\n", t)
        self.assertIn("branches-ignore: [ledger]", t)
        self.assertNotIn("contents: write", t)


class MarkerHelperTests(unittest.TestCase):
    def test_marker_helpers(self):
        self.assertEqual(ps.with_marker("x"), f"{M} x")
        self.assertEqual(ps.with_marker(f"{M} x"), f"{M} x")
        self.assertEqual(ps.without_marker(f"{M} x"), "x")
        self.assertEqual(ps.without_marker("x"), "x")

    def test_touches_site(self):
        self.assertTrue(ps.touches_site(["site/index.html"]))
        self.assertTrue(ps.touches_site(["models/a.py", "site/x.css"]))
        self.assertFalse(ps.touches_site(["sitemap.xml", "website/x", "docs/site/x"]))


SCRIPT = os.path.join(os.path.dirname(__file__), "..", "scripts", "pages_skip.py")


class LedgerSafeCliTests(Repo):
    def safe(self, base):
        return subprocess.run([sys.executable, "-I", SCRIPT, "--cwd", self.d, "ledger-safe", "--base", base],
                              capture_output=True, text=True)

    def test_clean_range_and_clean_staged_paths_are_safe(self):
        base = run(self.d, "rev-parse", "HEAD").strip()
        self.commit("candles/a.jsonl", "1", "data")
        self.write("candles/b.jsonl", "2")
        run(self.d, "add", "-A")
        self.assertEqual(self.safe(base).returncode, 0)

    def test_earlier_commit_in_the_range_that_changes_site_is_not_safe(self):
        base = run(self.d, "rev-parse", "HEAD").strip()
        self.commit("site/index.html", "v2", "earlier site change")
        self.commit("candles/a.jsonl", "1", "clean data on top")
        r = self.safe(base)
        self.assertEqual(r.returncode, 1)
        self.assertIn("site/", r.stderr)

    def test_site_added_and_removed_inside_the_range_is_still_not_safe(self):
        base = run(self.d, "rev-parse", "HEAD").strip()
        self.commit("site/tmp.html", "x", "add")
        run(self.d, "rm", "-q", "site/tmp.html")
        run(self.d, "commit", "-q", "-m", "remove")
        r = self.safe(base)
        self.assertEqual(r.returncode, 1)  # per-commit check, although the net diff is clean

    def test_staged_site_path_is_not_safe(self):
        base = run(self.d, "rev-parse", "HEAD").strip()
        self.write("site/injected.html", "x")
        run(self.d, "add", "-A")
        self.assertEqual(self.safe(base).returncode, 1)

    def test_unstaged_site_change_does_not_count(self):
        base = run(self.d, "rev-parse", "HEAD").strip()
        self.write("site/index.html", "changed but not staged")
        self.write("candles/x.jsonl", "{}")
        run(self.d, "add", "candles")
        self.assertEqual(self.safe(base).returncode, 0)

    def test_unknown_base_is_not_safe(self):
        self.assertEqual(self.safe("1" * 40).returncode, 2)

    def test_base_that_is_not_an_ancestor_is_not_safe(self):
        run(self.d, "checkout", "-q", "main")
        other = self.commit("docs/x.md", "x", "diverging commit")
        run(self.d, "checkout", "-q", "feat")
        self.commit("candles/a.jsonl", "1", "data")
        self.assertEqual(self.safe(other).returncode, 1)

    def test_not_a_git_repo_is_not_safe(self):
        with tempfile.TemporaryDirectory() as d:
            r = subprocess.run([sys.executable, "-I", SCRIPT, "--cwd", d, "ledger-safe", "--base", "HEAD"],
                               capture_output=True, text=True)
            self.assertEqual(r.returncode, 2)


class CollectWorkflowTests(unittest.TestCase):
    """collect.yml must verify the COMPLETE range against the actual remote ledger SHA before
    it can add the marker, and any doubt must lead to an unmarked commit, never a failure that
    holds back ledger data. These tests run the real shell of the step against a real
    (local, bare) remote with a shallow clone, like the workflow's worktree."""

    @staticmethod
    def step_text():
        with open(os.path.join(os.path.dirname(__file__), "..", ".github", "workflows", "collect.yml")) as f:
            text = f.read()
        end = text.index("\n  verify:\n") if "\n  verify:\n" in text else len(text)
        return text[text.index("Commit and push new data"):end]

    def test_marker_text_appears_once_and_only_after_the_range_check(self):
        step = self.step_text()
        self.assertEqual(step.count("[CF-Pages-Skip]"), 1)
        self.assertLess(step.index("git add -A"), step.index("ledger-safe"))
        self.assertLess(step.index("ledger-safe"), step.index('subject="[CF-Pages-Skip] $subject"'))
        self.assertLess(step.index('subject="[CF-Pages-Skip] $subject"'), step.index('git commit "${commit_args[@]}"'))
        self.assertIn("else", step[step.index("ledger-safe"):step.index('git commit "${commit_args[@]}"')])
        self.assertIn("::warning::", step)
        self.assertNotIn("staged-clean", step)

    def run_step(self, files, local_commits=(), remote="ok", diverge=False):
        import re
        import shutil
        step = self.step_text()
        script = re.search(r"run: \|\n((?:\s{10}.*\n?)+)", step).group(1)
        script = "\n".join(line[10:] for line in script.splitlines()).replace("git push origin ledger", "git log -1 --format=%s")
        with tempfile.TemporaryDirectory() as d:
            os.makedirs(os.path.join(d, "scripts"))
            shutil.copy(SCRIPT, os.path.join(d, "scripts", "pages_skip.py"))
            bare = os.path.join(d, "remote.git")
            seed = os.path.join(d, "seed")
            run(d, "init", "-q", "--bare", "-b", "ledger", bare)
            os.makedirs(seed)
            run(seed, "init", "-q", "-b", "ledger")
            with open(os.path.join(seed, "README.md"), "w") as f:
                f.write("ledger")
            run(seed, "add", "-A")
            run(seed, "commit", "-q", "-m", "seed")
            run(seed, "remote", "add", "origin", bare)
            run(seed, "push", "-q", "origin", "ledger")
            led = os.path.join(d, "ledger")
            run(d, "clone", "-q", "--depth", "1", "-b", "ledger", "file://" + bare, led)
            if diverge:  # the remote moves on after our checkout
                with open(os.path.join(seed, "other.txt"), "w") as f:
                    f.write("x")
                run(seed, "add", "-A")
                run(seed, "commit", "-q", "-m", "someone else pushed")
                run(seed, "push", "-q", "origin", "ledger")
                # and our local branch carries a commit the remote does not have
                with open(os.path.join(led, "mine.txt"), "w") as f:
                    f.write("x")
                run(led, "add", "-A")
                run(led, "commit", "-q", "-m", "local only")
            if remote == "missing":
                run(led, "remote", "set-url", "origin", "file://" + os.path.join(d, "does-not-exist.git"))
            for p, text in local_commits:
                os.makedirs(os.path.dirname(os.path.join(led, p)) or led, exist_ok=True)
                with open(os.path.join(led, p), "w") as f:
                    f.write(text)
                run(led, "add", "-A")
                run(led, "commit", "-q", "-m", f"local commit {p}")
            for p, text in files.items():
                os.makedirs(os.path.dirname(os.path.join(led, p)) or led, exist_ok=True)
                with open(os.path.join(led, p), "w") as f:
                    f.write(text)
            out_file = os.path.join(d, "github_output.txt")
            env = {**os.environ, "GH_TOKEN": "test-token", "GITHUB_OUTPUT": out_file,
                   "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@x", "GIT_COMMITTER_NAME": "t",
                   "GIT_COMMITTER_EMAIL": "t@x"}
            return subprocess.run(["bash", "-e", "-c", script], cwd=d, env=env, capture_output=True, text=True)

    @staticmethod
    def subject(r):
        return r.stdout.strip().splitlines()[-1]

    def test_clean_data_gets_the_marker(self):
        r = self.run_step({"candles/BTC/2026-12.jsonl": "{}"})
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertTrue(self.subject(r).startswith(M + " collect: "), r.stdout + r.stderr)

    def test_an_earlier_unpushed_clean_commit_still_gets_the_marker(self):
        r = self.run_step({"candles/b.jsonl": "{}"}, local_commits=[("candles/a.jsonl", "1")])
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertTrue(self.subject(r).startswith(M + " collect: "), r.stdout + r.stderr)

    def test_a_staged_site_path_is_committed_unmarked_with_a_warning(self):
        r = self.run_step({"candles/a.jsonl": "{}", "site/injected.html": "x"})
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertNotIn(M, self.subject(r))
        self.assertTrue(self.subject(r).startswith("collect: "))
        self.assertIn("::warning::", r.stdout + r.stderr)

    def test_an_earlier_unpushed_site_change_followed_by_clean_staged_data_is_unmarked(self):
        r = self.run_step({"candles/a.jsonl": "{}"}, local_commits=[("site/earlier.html", "x")])
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertNotIn(M, self.subject(r))
        self.assertIn("::warning::", r.stdout + r.stderr)

    def test_unreachable_remote_base_is_unmarked(self):
        r = self.run_step({"candles/a.jsonl": "{}"}, remote="missing")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertNotIn(M, self.subject(r))
        self.assertIn("::warning::", r.stdout + r.stderr)

    def test_a_diverged_remote_base_is_unmarked(self):
        r = self.run_step({"candles/a.jsonl": "{}"}, diverge=True)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertNotIn(M, self.subject(r))
        self.assertIn("::warning::", r.stdout + r.stderr)

    def test_missing_helper_is_unmarked_and_does_not_hold_back_data(self):
        import re
        step = self.step_text()
        script = re.search(r"run: \|\n((?:\s{10}.*\n?)+)", step).group(1)
        script = "\n".join(line[10:] for line in script.splitlines()).replace("git push origin ledger", "git log -1 --format=%s")
        with tempfile.TemporaryDirectory() as d:  # no scripts/ directory at all
            bare = os.path.join(d, "remote.git")
            run(d, "init", "-q", "--bare", "-b", "ledger", bare)
            led = os.path.join(d, "ledger")
            run(d, "clone", "-q", bare, led)
            run(led, "checkout", "-q", "-b", "ledger")
            with open(os.path.join(led, "a.jsonl"), "w") as f:
                f.write("{}")
            env = {**os.environ, "GH_TOKEN": "test-token", "GITHUB_OUTPUT": os.path.join(d, "github_output.txt"),
                   "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@x", "GIT_COMMITTER_NAME": "t",
                   "GIT_COMMITTER_EMAIL": "t@x"}
            r = subprocess.run(["bash", "-e", "-c", script], cwd=d, env=env, capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertNotIn(M, self.subject(r))

    def test_collect_is_read_only_and_publish_masks_auth_header(self):
        with open(os.path.join(os.path.dirname(__file__), "..", ".github", "workflows", "collect.yml")) as f:
            text = f.read()
        collect_section = text[text.index("\n  collect:\n"):text.index("\n  publish:\n")]
        publish_section = text[text.index("\n  publish:\n"):text.index("\n  verify:\n")]
        verify_end = (
            text.index("\n  foufi-publish:\n")
            if "\n  foufi-publish:\n" in text
            else len(text)
        )
        verify_section = text[text.index("\n  verify:\n"):verify_end]
        self.assertIn("contents: read", collect_section)
        self.assertNotIn("contents: write", collect_section)
        self.assertIn("contents: write", publish_section)
        self.assertIn("needs: publish", verify_section)
        self.assertIn("contents: read", verify_section)
        self.assertNotIn("contents: write", verify_section)
        self.assertIn("persist-credentials: false", verify_section)
        self.assertNotIn("GH_TOKEN", verify_section)
        self.assertNotIn("RESEARCH_READ_TOKEN", verify_section)
        self.assertNotIn("actions/cache", verify_section)
        self.assertNotIn("key: collect-", verify_section)
        self.assertNotIn("git push", verify_section)
        self.assertIn('echo "::add-mask::$b64"', publish_section)
        self.assertLess(
            publish_section.index('echo "::add-mask::$b64"'),
            publish_section.index('auth_header="AUTHORIZATION: basic $b64"'),
        )
        self.assertLess(
            publish_section.index('auth_header="AUTHORIZATION: basic $b64"'),
            publish_section.index('export GIT_CONFIG_VALUE_0="$auth_header"'),
        )
        self.assertLess(
            publish_section.index("scripts/ledger_integrity.py"),
            publish_section.index("Commit and push new data"),
        )
        for section_name, section_text in (("publish", publish_section), ("verify", verify_section)):
            in_run = False
            for line in section_text.splitlines():
                if line.strip() == "run: |":
                    in_run = True
                    continue
                if in_run:
                    if line and not line.startswith("          "):
                        in_run = False
                        continue
                    if "${{" in line:
                        self.fail(f"unexpected expression interpolation inside {section_name} run script: {line}")


class StrictCheckTests(Repo):
    def check(self, *extra):
        return subprocess.run([sys.executable, "-I", os.path.join(os.path.dirname(__file__), "..", "scripts", "pages_skip.py"),
                               "--cwd", self.d, "check", "--strict", *extra], capture_output=True, text=True)

    def test_marked_site_push_fails(self):
        self.commit("site/index.html", "v2", f"{M} ui")
        self.assertEqual(self.check("--base", "origin/main").returncode, 1)

    def test_marked_push_that_cannot_be_inspected_fails(self):
        self.commit("models/a.py", "1", f"{M} work")
        r = ps.analyse(ps.ZERO_SHA, "HEAD", self.d, main_ref="refs/remotes/origin/nope")
        self.assertIsNotNone(r["error"])
        self.assertTrue(r["unverified_marker"])
        out = subprocess.run([sys.executable, "-I", os.path.join(os.path.dirname(__file__), "..", "scripts", "pages_skip.py"),
                              "--cwd", self.d, "--main-ref", "refs/remotes/origin/nope", "check", "--strict",
                              "--base", ps.ZERO_SHA], capture_output=True, text=True)
        self.assertEqual(out.returncode, 1)
        self.assertIn("could not be inspected", out.stdout)

    def test_unmarked_uninspectable_push_does_not_fail(self):
        self.commit("models/a.py", "1", "work")
        r = ps.analyse(ps.ZERO_SHA, "HEAD", self.d, main_ref="refs/remotes/origin/nope")
        self.assertIsNotNone(r["error"])
        self.assertFalse(r["unverified_marker"])


class PrePushHookTests(Repo):
    """The hook must refuse BEFORE the push reaches the remote, and it must be the
    real git mechanism (a real `git push` against a local bare remote)."""

    def setUp(self):
        super().setUp()
        self.remote = os.path.join(self.d, "remote.git")
        run(self.d, "init", "-q", "--bare", self.remote)
        run(self.d, "remote", "add", "origin", self.remote)
        run(self.d, "push", "-q", "origin", "main")
        run(self.d, "fetch", "-q", "origin")
        hooks = os.path.join(self.d, ".githooks")
        os.makedirs(hooks)
        hook = os.path.join(hooks, "pre-push")
        script = os.path.join(os.path.dirname(__file__), "..", "scripts", "pages_skip.py")
        with open(hook, "w") as f:
            f.write(f'#!/bin/sh\nexec {sys.executable} "{os.path.abspath(script)}" pre-push "$@"\n')
        os.chmod(hook, 0o755)
        run(self.d, "config", "core.hooksPath", ".githooks")

    def push(self, *refs):
        env = {**os.environ, "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@x", "GIT_COMMITTER_NAME": "t",
               "GIT_COMMITTER_EMAIL": "t@x"}
        return subprocess.run(["git", "push", "origin", *(refs or ["feat"])], cwd=self.d, env=env,
                              capture_output=True, text=True)

    def remote_has(self, branch):
        return subprocess.run(["git", "--git-dir", self.remote, "rev-parse", "--verify", "--quiet", branch],
                              capture_output=True, text=True).returncode == 0

    def test_marked_push_with_an_earlier_site_change_is_refused_and_nothing_is_pushed(self):
        self.commit("site/index.html", "v2", "ui")
        self.commit("models/a.py", "1", f"{M} work")
        r = self.push()
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("REFUSED", r.stderr)
        self.assertFalse(self.remote_has("feat"))

    def test_marked_non_site_push_is_allowed(self):
        self.commit("models/a.py", "1", f"{M} work")
        self.assertEqual(self.push().returncode, 0)
        self.assertTrue(self.remote_has("feat"))

    def test_unmarked_site_push_is_allowed(self):
        self.commit("site/index.html", "v2", "ui")
        self.assertEqual(self.push().returncode, 0)
        self.assertTrue(self.remote_has("feat"))

    def test_second_push_only_inspects_the_new_commits(self):
        self.commit("site/index.html", "v2", "ui, pushed earlier")
        self.assertEqual(self.push().returncode, 0)
        run(self.d, "fetch", "-q", "origin")
        self.commit("models/a.py", "1", f"{M} work")
        self.assertEqual(self.push().returncode, 0)

    def test_branch_deletion_is_not_inspected(self):
        self.commit("models/a.py", "1", "work")
        self.assertEqual(self.push().returncode, 0)
        r = self.push(":feat")
        self.assertEqual(r.returncode, 0)

    def test_fixing_the_message_lets_the_push_through(self):
        self.commit("site/index.html", "v2", f"{M} ui")
        self.assertNotEqual(self.push().returncode, 0)
        env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
        env.update(HOME=self.d, GIT_CONFIG_NOSYSTEM="1")
        subprocess.run([sys.executable, "-I", os.path.join(os.path.dirname(__file__), "..", "scripts", "pages_skip.py"),
                        "--cwd", self.d, "ensure", "--apply"], env=env, check=True, capture_output=True)
        self.assertEqual(self.subject(), "ui")
        self.assertEqual(self.push().returncode, 0)


if __name__ == "__main__":
    unittest.main()
