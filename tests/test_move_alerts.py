"""Alerts of the Muse AI: only a true one from the right writer is stored, and a late reason is refused. All values are invented."""
import datetime as dt
import json
from pathlib import Path

import pytest
import yaml

from models import move_alerts as ma

NOW = dt.datetime(2026, 12, 24, 15, 11, tzinfo=dt.timezone.utc)
ALERT = dt.datetime(2026, 12, 24, 14, 20, tzinfo=dt.timezone.utc)
OK = {"schema": ma.SCHEMA, "test": False, "stage": "first", "alert_id": "2026-12-24T14:20Z", "move_start_utc": "2026-12-24T13:30:00Z",
      "alert_utc": "2026-12-24T14:20:00Z", "price_1h_ago": 50000, "price_now": 48300, "move_pct": -3.4, "reason": "New tariffs on imports.",
      "news_type": "political_threat", "words_or_decision": "words", "duration": "short", "event_utc": "2026-12-24T13:20:00Z",
      "sources": [{"name": "Example News", "url": "https://example.com/a", "published_utc": "2026-12-24T13:24:00Z"}]}


def ledger(root, until=dt.datetime(2026, 12, 24, 15, 0, tzinfo=dt.timezone.utc)):
    """50,000 until 13:30, then 48,300."""
    folder, lines, t = root / "candles" / ma.SOURCE / "BTC/15m", ["open_time_ms,open,high,low,close"], ALERT.replace(hour=0, minute=0)
    while t < until:
        p = 50000 if t < ALERT.replace(hour=13, minute=30) else 48300
        lines.append(f"{int(t.timestamp() * 1000)},{p},{p + 40},{p - 40},{p}")
        t += dt.timedelta(minutes=15)
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "2026-12.csv").write_text("\n".join(lines) + "\n")
    if not (root / "summary.json").exists():
        (root / "summary.json").write_text(json.dumps({"news": {"rows": [1]}}))
    return root


def body(**change):
    return "Bitcoin fell.\n\n```json\n" + json.dumps({**OK, **change}) + "\n```"


def go(root, *bodies, now=NOW, posted=ALERT + dt.timedelta(minutes=4)):
    return ma.run(root, now, lambda _: [(str(i), posted + dt.timedelta(minutes=i), b) for i, b in enumerate(bodies)])


def stored(root):
    return [json.loads(x) for f in (root / "context/moves").glob("*.jsonl") for x in f.read_text().splitlines()]


def test_a_good_alert_is_stored_once_and_the_rest_of_the_summary_stays(tmp_path):
    root = ledger(tmp_path)
    card = go(root, body())
    assert (card["move_pct"], card["reason"], card["stage"]) == (-3.4, "New tariffs on imports.", "first")
    assert go(root, body(), body(reason="Another text.")) == card and len(stored(root)) == 1
    assert json.loads((root / "summary.json").read_text()) == {"news": {"rows": [1]}, "move": card}


def test_the_update_gives_the_reason_and_the_first_comment_the_move(tmp_path):
    none = {"reason": "no clear reason", "news_type": "none", "event_utc": None, "sources": [], "words_or_decision": "unknown", "duration": "unknown"}
    root = ledger(tmp_path)
    first = go(root, body(**none))
    assert first["reason"] is None and first["stage"] == "first" and "sources" not in first
    both = go(root, body(**none), body(stage="update", price_now=48310, move_pct=-3.38))
    assert (both["stage"], both["reason"], both["price_alert"]) == ("update", OK["reason"], 48300) and len(stored(root)) == 2


def test_a_test_alert_and_a_comment_without_an_alert_do_nothing(tmp_path):
    assert go(ledger(tmp_path), body(test=True), "Hello") is None and stored(tmp_path) == []


@pytest.mark.parametrize("change", [
    {"schema": "cpx-muse-alert/2"}, {"test": None}, {"test": "false"}, {"stage": "last"}, {"alert_id": "2026-12-24"}, {"alert_id": "2026-12-24T14:40Z"},
    {"alert_id": "2026-12-20T14:20Z"}, {"move_start_utc": "2026-12-24T11:00:00Z"}, {"move_start_utc": "2026-12-24T14:30:00Z"},
    {"move_pct": 3.4}, {"move_pct": -5}, {"price_now": 49000, "move_pct": -2.0}, {"price_now": float("nan")}, {"price_now": True},
    {"price_1h_ago": 51000, "price_now": 49266}, {"price_1h_ago": 50000, "price_now": 47500, "move_pct": -5.0},
    {"news_type": "x"}, {"words_or_decision": []}, {"duration": None}, {"reason": ""}, {"reason": "x" * 301}, {"reason": "See https://a.example"},
    {"reason": "Write to a@b.example"}, {"event_utc": "yesterday"}, {"sources": None}, {"sources": OK["sources"] * 3},
    {"sources": [{**OK["sources"][0], "url": "http://example.com"}]}, {"sources": [{**OK["sources"][0], "url": "javascript:alert(1)"}]},
    {"sources": [{**OK["sources"][0], "published_utc": "2026-12-24T20:00:00Z"}]}])
def test_a_wrong_alert_is_not_stored(tmp_path, change, capsys):
    assert go(ledger(tmp_path), body(**change)) is None and stored(tmp_path) == []
    assert "not accepted" in capsys.readouterr().out


def test_two_data_blocks_are_not_accepted(tmp_path):
    assert go(ledger(tmp_path), body() + body()) is None


@pytest.mark.parametrize("change,kept", [
    ({}, True), ({"event_utc": "2026-12-24T13:30:00Z"}, True), ({"event_utc": "2026-12-24T13:31:00Z"}, False), ({"event_utc": None}, True),
    ({"sources": [{**OK["sources"][0], "published_utc": "2026-12-24T14:00:00Z"}]}, True),
    ({"event_utc": None, "sources": [{**OK["sources"][0], "published_utc": "2026-12-24T14:00:00Z"}]}, False), ({"sources": []}, False)])
def test_news_from_after_the_start_of_the_move_is_not_a_reason(tmp_path, change, kept):
    card = go(ledger(tmp_path), body(**change))
    assert card["move_pct"] == -3.4 and (card["reason"] is not None) == kept and stored(tmp_path)[0]["refused"] == (not kept)


def test_an_alert_that_is_newer_than_our_prices_waits_for_the_next_hour(tmp_path, capsys):
    root = ledger(tmp_path, until=ALERT.replace(minute=15))
    assert go(root, body()) is None and stored(root) == [] and "waits" in capsys.readouterr().out
    assert go(ledger(root), body(), now=NOW + dt.timedelta(hours=1))["reason"]


def test_the_card_ends_after_24_hours_and_a_failed_read_keeps_it(tmp_path):
    root = ledger(tmp_path)
    go(root, body())

    def broken(_):
        raise RuntimeError("HTTP 500")
    assert ma.run(root, ALERT + dt.timedelta(hours=24), broken)["reason"]
    assert ma.run(root, ALERT + dt.timedelta(hours=24, seconds=1), broken) is None and len(stored(root)) == 1


def test_only_an_unedited_comment_of_the_muse_app_under_the_owner_account_counts():
    def c(i, slug="meta-muse-ai", login="quiquandon-oss", edited="2026-12-24T14:24:00Z"):
        return {"id": i, "created_at": "2026-12-24T14:24:00Z", "updated_at": edited, "body": "x", "user": {"login": login},
                "performed_via_github_app": {"slug": slug} if slug else None}
    rows = [c(1), c(2, slug=None), c(3, slug="other"), c(4, login="other"), c(5, edited="2026-12-24T14:25:00Z")]
    seen = {}

    def http(url, headers):
        seen.update(url=url, headers=headers)
        return rows
    assert [x[0] for x in ma.read_comments(NOW, {"GITHUB_TOKEN": "t"}, http)] == ["1"]
    assert "/issues/98/comments?" in seen["url"] and seen["headers"] == {"Authorization": "Bearer t"}


def test_the_hourly_run_reads_the_alerts_after_the_prices_and_cannot_stop_the_rest():
    jobs = yaml.safe_load((Path(__file__).resolve().parents[1] / ".github/workflows/collect.yml").read_text())["jobs"]
    steps = jobs["collect"]["steps"]
    i = next(i for i, s in enumerate(steps) if "models.move_alerts run" in s.get("run", ""))
    assert steps[i]["continue-on-error"] is True and steps[i]["timeout-minutes"] <= 2 and set(steps[i]["env"]) == {"GITHUB_TOKEN"}
    assert any("cpx-collect ledger BTC" in s.get("run", "") for s in steps[:i]) and any("cpx-report ledger BTC" in s.get("run", "") for s in steps[:i])
    assert jobs["collect"]["permissions"] == {"contents": "read"}
