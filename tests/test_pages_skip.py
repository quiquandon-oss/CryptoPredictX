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


class StagedCleanTests(Repo):
    def staged_clean(self, cwd=None):
        return subprocess.run([sys.executable, "-I", os.path.join(os.path.dirname(__file__), "..", "scripts", "pages_skip.py"),
                               "--cwd", cwd or self.d, "staged-clean"], capture_output=True, text=True)

    def test_clean_when_only_non_site_paths_are_staged(self):
        self.write("candles/BTC/2026-12.jsonl", "{}")
        run(self.d, "add", "-A")
        self.assertEqual(self.staged_clean().returncode, 0)

    def test_not_clean_when_a_site_path_is_staged(self):
        self.write("candles/BTC/2026-12.jsonl", "{}")
        self.write("site/injected.html", "x")
        run(self.d, "add", "-A")
        r = self.staged_clean()
        self.assertEqual(r.returncode, 1)
        self.assertIn("site/", r.stderr)

    def test_unstaged_site_change_does_not_count(self):
        self.write("site/index.html", "changed but not staged")
        self.write("candles/x.jsonl", "{}")
        run(self.d, "add", "candles")
        self.assertEqual(self.staged_clean().returncode, 0)

    def test_not_a_git_repo_is_not_clean(self):
        with tempfile.TemporaryDirectory() as d:
            self.assertEqual(self.staged_clean(d).returncode, 2)


class CollectWorkflowTests(unittest.TestCase):
    """collect.yml must check the staged paths BEFORE it can add the marker, and an
    unclean or unverifiable check must lead to an unmarked commit, never a failure
    that holds back ledger data."""

    @staticmethod
    def step():
        with open(os.path.join(os.path.dirname(__file__), "..", ".github", "workflows", "collect.yml")) as f:
            text = f.read()
        return text[text.index("Commit and push new data"):]

    def test_marker_is_only_added_after_the_staged_check(self):
        step = self.step()
        self.assertEqual(step.count("[CF-Pages-Skip]"), 1)  # only in the conditional assignment
        self.assertLess(step.index("git add -A"), step.index("staged-clean"))
        self.assertLess(step.index("staged-clean"), step.index('subject="[CF-Pages-Skip] $subject"'))
        self.assertLess(step.index('subject="[CF-Pages-Skip] $subject"'), step.index('git commit -q -m "$subject"'))
        self.assertNotIn('git commit -q -m "[CF-Pages-Skip]', step)

    def run_step(self, files):
        """Run the real shell of the step in a temp checkout with a ledger repo."""
        import re
        import shutil
        step = self.step()
        script = re.search(r"run: \|\n((?:\s{10}.*\n?)+)", step).group(1)
        script = "\n".join(line[10:] for line in script.splitlines())
        script = script.replace("git push origin ledger", "git log -1 --format=%s")
        with tempfile.TemporaryDirectory() as d:
            os.makedirs(os.path.join(d, "scripts"))
            shutil.copy(os.path.join(os.path.dirname(__file__), "..", "scripts", "pages_skip.py"),
                        os.path.join(d, "scripts", "pages_skip.py"))
            led = os.path.join(d, "ledger")
            os.makedirs(led)
            run(led, "init", "-q", "-b", "ledger")
            for p, text in files.items():
                os.makedirs(os.path.dirname(os.path.join(led, p)) or led, exist_ok=True)
                with open(os.path.join(led, p), "w") as f:
                    f.write(text)
            env = {**os.environ, "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@x", "GIT_COMMITTER_NAME": "t",
                   "GIT_COMMITTER_EMAIL": "t@x"}
            return subprocess.run(["bash", "-e", "-c", script], cwd=d, env=env, capture_output=True, text=True)

    def test_real_step_marks_a_clean_ledger_commit(self):
        r = self.run_step({"candles/BTC/2026-12.jsonl": "{}"})
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertTrue(r.stdout.strip().startswith(M + " collect: "), r.stdout)

    def test_real_step_does_not_mark_when_a_site_path_is_staged(self):
        r = self.run_step({"candles/BTC/2026-12.jsonl": "{}", "site/injected.html": "x"})
        self.assertEqual(r.returncode, 0, r.stderr)
        subject = r.stdout.strip().splitlines()[-1]
        self.assertTrue(subject.startswith("collect: "), r.stdout)
        self.assertNotIn(M, subject)
        self.assertIn("::warning::", r.stdout + r.stderr)

    def test_real_step_does_not_mark_when_the_check_cannot_run(self):
        # the helper is missing: the check fails, the data is still committed, unmarked
        import re
        step = self.step()
        script = re.search(r"run: \|\n((?:\s{10}.*\n?)+)", step).group(1)
        script = "\n".join(line[10:] for line in script.splitlines()).replace("git push origin ledger", "git log -1 --format=%s")
        with tempfile.TemporaryDirectory() as d:
            led = os.path.join(d, "ledger")
            os.makedirs(led)
            run(led, "init", "-q", "-b", "ledger")
            with open(os.path.join(led, "a.jsonl"), "w") as f:
                f.write("{}")
            env = {**os.environ, "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@x", "GIT_COMMITTER_NAME": "t",
                   "GIT_COMMITTER_EMAIL": "t@x"}
            r = subprocess.run(["bash", "-e", "-c", script], cwd=d, env=env, capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertNotIn(M, r.stdout.strip().splitlines()[-1])

    def test_unclean_check_commits_without_the_marker_and_warns(self):
        step = self.step()
        self.assertIn("else", step[step.index("staged-clean"):step.index("git commit")])
        self.assertIn("::warning::", step)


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
