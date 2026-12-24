"""QUI-75: remove single records on synthetic data, with the real collector program."""
import json
import os
import subprocess
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import foufi_purge as f  # noqa: E402

NOW = datetime(2026, 12, 24, tzinfo=timezone.utc)


def g(cwd, *a):
    return subprocess.run(["git", "-C", str(cwd), *a], check=True, capture_output=True, text=True).stdout.strip()


def rec(video, days, version=1, title=None):
    seen = (NOW - timedelta(days=days)).strftime("%Y-%m-%dT%H:%M:%SZ")
    return json.dumps({"video_id": video, "version": version, "content_sha256": "0" * 64, "first_seen_utc": seen,
                       "title": title or f"SECRET-{video}-{version}", "description": "é SECRET"}, ensure_ascii=False) + "\n"


def commit(repo, name, text):
    (repo / name).parent.mkdir(exist_ok=True)
    (repo / name).write_text(text, encoding="utf-8")
    g(repo, "add", "-A")
    g(repo, "commit", "-qm", "data")


@pytest.fixture
def store(tmp_path, monkeypatch):
    for who in ("AUTHOR", "COMMITTER"):
        monkeypatch.setenv(f"GIT_{who}_NAME", "t")
        monkeypatch.setenv(f"GIT_{who}_EMAIL", "t@example.invalid")
    s = tmp_path / "store"
    s.mkdir()
    g(s, "init", "-qb", "main")
    commit(s, "docs/readme.md", "text")
    commit(s, "foufi/2026-06.jsonl", rec("old", 171) + rec("keep", 10) + rec("edge", 170))
    g(s, "branch", "side")
    g(s, "tag", "-a", "v1", "-m", "v1")
    commit(s, "foufi/2026-12.jsonl", rec("new", 1) + rec("old", 2, 2))
    return s


def everything(repo):
    return b"\0".join(f.objects(repo)).decode()


def test_expired_removes_only_records_of_170_days_or_more(store):
    out = f.purge(store, now=NOW)
    assert out["records_removed"] == 2 and out["before"] != out["after"]
    assert (store / "foufi/2026-06.jsonl").read_text(encoding="utf-8") == rec("keep", 10)
    assert (store / "foufi/2026-12.jsonl").read_text(encoding="utf-8") == rec("new", 1) + rec("old", 2, 2)
    for ref in ("side", "v1"):
        assert g(store, "show", f"{ref}:foufi/2026-06.jsonl") + "\n" == rec("keep", 10)
    held = everything(store)
    assert "SECRET-old-1" not in held and "SECRET-edge-1" not in held and "SECRET-old-2" in held
    assert not (store / f.BLOCKED).exists() and g(store, "status", "--porcelain") == ""


def test_one_second_before_170_days_is_kept(store):
    assert f.purge(store, now=NOW - timedelta(seconds=1))["records_removed"] == 1
    assert "SECRET-edge-1" in everything(store)


def test_takedown_removes_every_version_and_blocks_the_video(store):
    out = f.purge(store, ids=["old"])
    assert out["records_removed"] == 2 and out["videos"] == 1
    held = everything(store)
    assert "SECRET-old" not in held and all(f"SECRET-{v}-1" in held for v in ("keep", "edge", "new"))
    assert (store / f.BLOCKED).read_text() == "old\n"
    f.purge(store, ids=["new"])
    assert (store / f.BLOCKED).read_text() == "new\nold\n" and not (store / "foufi/2026-12.jsonl").exists()


def test_block_list_is_on_every_branch_and_tag(store):
    g(store, "switch", "-q", "--orphan", "empty")
    commit(store, "docs/other.md", "text")  # no foufi folder on this branch
    g(store, "switch", "-q", "main")
    f.purge(store, ids=["old"])
    f.purge(store, ids=["new"])
    refs = g(store, "for-each-ref", "--format=%(refname)").split()
    assert len(refs) == 4
    for commit_id in [*refs, *g(store, "rev-list", "--all").split()]:
        assert g(store, "show", f"{commit_id}:{f.BLOCKED}").split() == ["new", "old"]


def test_video_id_that_starts_with_a_dash(store):
    commit(store, "foufi/2026-11.jsonl", rec("-x_1", 1) + rec("x_1", 1))
    f.purge(store, ids=["-x_1"])
    assert (store / "foufi/2026-11.jsonl").read_text(encoding="utf-8") == rec("x_1", 1)


def test_record_only_in_history_is_removed(store):
    commit(store, "foufi/2026-12.jsonl", rec("new", 1))
    f.purge(store, ids=["old"])
    assert "SECRET-old" not in everything(store)


def test_restored_copy_does_not_bring_the_record_back(store, tmp_path):
    f.purge(store, ids=["old"])
    g(store, "bundle", "create", str(tmp_path / "b"), "--all")
    subprocess.run(["git", "clone", "-q", "--mirror", str(tmp_path / "b"), str(tmp_path / "r")], check=True)
    assert "SECRET-old" not in everything(tmp_path / "r")


def test_nothing_expired_changes_nothing(store):
    out = f.purge(store, now=NOW - timedelta(days=30))
    assert out["records_removed"] == 0 and out["before"] == out["after"]


def bad_line(s):
    commit(s, "foufi/2026-12.jsonl", "SECRET not json\n")


def no_date(s):
    row = json.loads(rec("a", 1))
    del row["first_seen_utc"]
    commit(s, "foufi/2026-12.jsonl", json.dumps(row) + "\n")


@pytest.mark.parametrize("change,message", [
    (bad_line, "cannot be read"), (no_date, "cannot be read"),
    (lambda s: commit(s, "foufi/2026-12.jsonl", rec("a", 1).replace("Z\"", "\"")), "no time zone"),
    (lambda s: commit(s, "other/x.jsonl", rec("a", 1)), "outside foufi/"),
    (lambda s: g(s, "remote", "add", "origin", "https://example.invalid/x"), "has a remote"),
    (lambda s: (s / "extra").write_text("x"), "not clean"),
    (lambda s: g(s, "update-ref", "refs/remotes/origin/main", "HEAD"), "only branches and tags"),
])
def test_unsafe_store_is_refused_and_unchanged(store, change, message):
    change(store)
    before = g(store, "for-each-ref")
    with pytest.raises(f.Fail, match=message) as e:
        f.purge(store, ids=["old"])
    assert "SECRET" not in str(e.value) and g(store, "for-each-ref") == before


@pytest.mark.parametrize("ids,message", [
    (["old", "absent"], "1 of the video IDs are not in the store"), (["a b"], "not valid"), ([], "give a date")])
def test_wrong_ids_change_nothing(store, ids, message):
    before = g(store, "for-each-ref")
    with pytest.raises(f.Fail, match=message):
        f.purge(store, ids=ids)
    assert g(store, "for-each-ref") == before


def test_command_line_shows_counts_only(store):
    def cli(*a):
        return subprocess.run([sys.executable, str(ROOT / "scripts/foufi_purge.py"), *a], capture_output=True, text=True)
    ok = cli("takedown", str(store), "old")
    assert ok.returncode == 0 and json.loads(ok.stdout)["records_removed"] == 2
    bad_line(store)
    failed = cli("expired", str(store), "--now", "2026-12-24T00:00:00Z")
    assert failed.returncode == 1 and "cannot be read" in failed.stderr
    assert cli("expired", str(store), "--now", "2999-01-01T00:00:00Z").returncode == 1
    assert "SECRET" not in ok.stdout + ok.stderr + failed.stdout + failed.stderr


@pytest.fixture
def collect(tmp_path):
    found = [p for p in (ROOT / "target/release/cpx-foufi-shadow", ROOT / "target/debug/cpx-foufi-shadow") if p.exists()]
    if not found:
        if os.environ.get("CI"):
            pytest.fail("cpx-foufi-shadow must be built in CI")
        pytest.skip("cpx-foufi-shadow is not built")
    binary = max(found, key=lambda p: p.stat().st_mtime)

    def run(xml, private, public, day):
        source = tmp_path / "feed.xml"
        source.write_text(xml, encoding="utf-8")
        return subprocess.run([str(binary), "--input", str(source), "--public-out", str(public),
                               "--private-out", str(private), "--existing-public", str(public),
                               "--wall-start-utc", f"{day}T00:00:00Z", "--wall-after-utc", f"{day}T00:00:01Z",
                               "--elapsed-secs", "0.5"], capture_output=True, text=True)
    return run


FEED = (ROOT / "crates/cpx-ingest/tests/fixtures/foufi_atom_synthetic.xml").read_text(encoding="utf-8")


def rows(folder):
    return [json.loads(x) for p in sorted((folder / "foufi").glob("*.jsonl"))
            for x in p.read_text(encoding="utf-8").splitlines()]


def changed_titles():
    head, *entries = FEED.split("<entry>")
    return "<entry>".join([head, *(e.replace("</title>", " v2</title>", 1) for e in entries)])


@pytest.mark.parametrize("ref", ["main", "side", "v1"])
def test_collector_records_the_date_and_never_stores_a_removed_video_again(store, collect, tmp_path, ref):
    public = tmp_path / "public"
    for old in (store / "foufi").glob("*.jsonl"):
        old.unlink()
    assert collect(FEED, store, public, "2026-12-21").returncode == 0
    first = rows(store)
    assert {r["first_seen_utc"] for r in first} == {r["first_seen_utc"] for r in rows(public)}
    g(store, "add", "-A")
    g(store, "commit", "-qm", "collected")
    video = first[0]["video_id"]
    f.purge(store, ids=[video])
    g(store, "switch", "-q", "-C", "collector", ref)  # the collector runs from this branch or tag
    kept_public = rows(public)
    run = collect(changed_titles(), store, public, "2026-12-22")
    assert run.returncode == 0, run.stderr
    after = rows(store)
    others = {r["video_id"] for r in first} - {video}
    # The changed titles of the other videos are stored; the removed video is not, anywhere.
    stored = {r["video_id"] for r in after}
    assert others and others <= stored and video not in stored
    new_public = rows(public)
    assert len(new_public) > len(kept_public)
    assert [r for r in new_public if r["video_id"] == video] == [r for r in kept_public if r["video_id"] == video]


@pytest.mark.parametrize("text", ["bad id\n", "\n", "a\n\nb\n"])
def test_collector_stops_on_a_damaged_block_list(tmp_path, collect, text):
    private, public = tmp_path / "priv", tmp_path / "pub"
    (private / "foufi").mkdir(parents=True)
    (private / f.BLOCKED).write_text(text)
    run = collect(FEED, private, public, "2026-12-21")
    assert run.returncode == 1 and "reason=blocked_ids_invalid" in run.stderr
    assert not public.exists() and not list((private / "foufi").glob("*.jsonl"))
