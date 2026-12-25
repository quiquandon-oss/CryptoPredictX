"""The two cards of the Muse AI: a wrong entry is left out, a good list replaces the old one. All values are invented."""
import datetime as dt
import json
from pathlib import Path

import pytest
import yaml

from models import muse_cards as mc

POSTED = dt.datetime(2026, 12, 24, 14, 0, tzinfo=dt.timezone.utc)
NOW = POSTED + dt.timedelta(minutes=11)
EVENT = {"time_utc": "2026-12-30T19:00:00Z", "all_day": False, "importance": 2, "name": "Notes of the US central bank",
         "why": "Shows what it thinks about interest rates.", "url": "https://www.federalreserve.gov/newsevents/a.htm"}
VOICE = {"said_utc": "2026-12-24T08:10:00Z", "who": "US government", "text": "New taxes on imports could start in February.", "words_or_decision": "words",
         "topic": "trade", "source": "Reuters", "url": "https://www.reuters.com/a", "published_utc": "2026-12-24T08:20:00Z"}


def body(**data):
    return "Text for people.\n\n```json\n" + json.dumps({"schema": mc.SCHEMA, "test": False, **data}) + "\n```"


def go(root, *bodies, now=NOW, posted=POSTED):
    if not (root / "summary.json").exists():
        (root / "summary.json").write_text(json.dumps({"move": None}))
    return mc.run(root, now, lambda _: [(str(i), posted + dt.timedelta(minutes=i), b) for i, b in enumerate(bodies)])


def stored(root):
    return [json.loads(x) for f in (root / "context/muse").glob("*.jsonl") for x in f.read_text().splitlines()]


def test_both_lists_are_stored_once_and_the_rest_of_the_summary_stays(tmp_path):
    out = go(tmp_path, body(events=[EVENT], voices=[VOICE]))
    assert out["events"]["rows"] == [EVENT] and out["voices"]["rows"] == [VOICE]
    assert out["last"] == {"ref": "0", "posted_at": "2026-12-24T14:00:00Z", "accepted": True, "test": False, "problems": []}
    assert go(tmp_path, body(events=[EVENT], voices=[VOICE])) == out and len(stored(tmp_path)) == 1
    assert json.loads((tmp_path / "summary.json").read_text()) == {"move": None, "muse": out}


def test_a_new_list_replaces_only_its_own_card(tmp_path):
    out = go(tmp_path, body(events=[EVENT], voices=[VOICE]), body(voices=[]))
    assert out["events"]["rows"] == [EVENT] and out["voices"]["rows"] == [] and len(stored(tmp_path)) == 2


@pytest.mark.parametrize("when,day,ok", [
    ("2026-12-31T14:00:00Z", False, True), ("2026-12-31T14:00:01Z", False, False), ("2026-12-31T00:00:00Z", True, True), ("2027-01-01T00:00:00Z", True, False)])
def test_the_card_ends_exactly_seven_days_after_the_comment(when, day, ok):
    lists, problems = mc.parse(body(events=[{**EVENT, "time_utc": when, "all_day": day}, EVENT]), POSTED)
    assert len(lists["events"]) == 1 + ok and problems == ([] if ok else ["events 1: not in the next 7 days"])


def test_the_entries_are_in_the_order_of_the_card(tmp_path):
    late, early = {**EVENT, "time_utc": "2026-12-31T13:30:00Z"}, {**VOICE, "said_utc": "2026-12-24T07:00:00Z"}
    out = go(tmp_path, body(events=[late, EVENT], voices=[early, VOICE]))
    assert out["events"]["rows"] == [EVENT, late] and out["voices"]["rows"] == [VOICE, early]


@pytest.mark.parametrize("change,why", [
    ({"time_utc": "2026-12-24T13:00:00Z"}, "next 7 days"), ({"time_utc": "2027-01-05T13:00:00Z"}, "next 7 days"), ({"time_utc": "Friday"}, "bad time"),
    ({"all_day": True}, "bad all_day"), ({"all_day": 1}, "bad all_day"), ({"importance": 4}, "bad importance"), ({"importance": True}, "bad importance"),
    ({"name": ""}, "bad name"), ({"name": "x" * 61}, "bad name"), ({"why": "See www.example.com"}, "bad why"), ({"url": None}, "bad source"),
    ({"url": "http://www.federalreserve.gov/a"}, "bad source"), ({"url": "https://example.com/a"}, "not an official source"),
    ({"url": "https://federalreserve.gov.example.com/a"}, "not an official source"), ({"url": "https://myfederalreserve.gov/a"}, "not an official source")])
def test_a_wrong_event_is_left_out_and_the_others_stay(tmp_path, change, why):
    out = go(tmp_path, body(events=[{**EVENT, **change}, EVENT]))
    assert out["events"]["rows"] == [EVENT] and out["last"]["accepted"]
    assert len(out["last"]["problems"]) == 1 and out["last"]["problems"][0].startswith("events 1: ") and why in out["last"]["problems"][0]


@pytest.mark.parametrize("change", [
    {"said_utc": "2026-12-23T13:59:00Z"}, {"said_utc": "2026-12-24T14:30:00Z"}, {"published_utc": "2026-12-24T08:00:00Z"}, {"published_utc": "2026-12-24T15:00:00Z"},
    {"who": ""}, {"text": "x" * 161}, {"text": "Write to a@b.example"}, {"words_or_decision": "x"}, {"topic": []}, {"source": None}, {"url": "javascript:alert(1)"}])
def test_a_wrong_voice_is_left_out(tmp_path, change):
    assert go(tmp_path, body(voices=[{**VOICE, **change}, VOICE]))["voices"]["rows"] == [VOICE]


@pytest.mark.parametrize("url", [
    "https://example.com/a", "https://reuters.com.example.com/a", "https://myreuters.com/a", "https://example.com/reuters.com", "https://example.com?reuters.com",
    "https://example.com#.reuters.com", "https://x.com/somebody/status/1", "https://reuters.com.", "https://REUTERS.com:x@example.com/a", "https:///reuters.com"])
def test_a_voice_from_an_unknown_site_is_left_out_and_said_so(tmp_path, url):
    out = go(tmp_path, body(voices=[{**VOICE, "url": url}, VOICE]))
    assert out["voices"]["rows"] == [VOICE] and out["last"]["problems"][0] in ("voices 1: not an official or well-known source", "voices 1: bad source")


@pytest.mark.parametrize("url", ["https://www.ecb.europa.eu/press/a", "https://www.whitehouse.gov/a", "https://www.gov.uk/a", "https://apnews.com/a", "https://asia.nikkei.com/a"])
def test_a_voice_can_use_the_original_publication_or_a_known_newsroom(tmp_path, url):
    assert go(tmp_path, body(voices=[{**VOICE, "url": url}]))["voices"]["rows"][0]["url"] == url


def test_a_newsroom_is_not_enough_for_the_date_of_an_event(tmp_path):
    assert go(tmp_path, body(events=[{**EVENT, "url": VOICE["url"]}, EVENT]))["last"]["problems"] == ["events 1: not an official source"]


@pytest.mark.parametrize("text", [
    body(), body(events={}), body(events=[EVENT] * 11), body(voices=[VOICE] * 6), body(events=[EVENT], test="no"), body(events=[EVENT], schema="cpx-muse-cards/2"),
    body(events=[EVENT]) + body(events=[EVENT]), "cpx-muse-cards without data", "```json\n{cpx-muse-cards\n```", body(events=[{**EVENT, "importance": 9}, 3])])
def test_a_comment_that_cannot_be_used_keeps_the_old_card_and_says_why(tmp_path, text):
    out = go(tmp_path, body(events=[EVENT]), text)
    assert out["events"]["rows"] == [EVENT] and len(stored(tmp_path)) == 1
    assert out["last"]["ref"] == "1" and not out["last"]["accepted"] and out["last"]["problems"]


def test_a_test_comment_is_checked_but_not_shown(tmp_path):
    out = go(tmp_path, body(events=[EVENT, {**EVENT, "importance": 9}], test=True))
    assert "events" not in out and not (tmp_path / "context").exists()
    assert out["last"]["accepted"] and out["last"]["test"] and out["last"]["problems"] == ["events 2: bad importance"]


def test_old_entries_leave_the_card_and_a_failed_read_keeps_it(tmp_path):
    day = {**EVENT, "time_utc": "2026-12-25T00:00:00Z", "all_day": True}
    go(tmp_path, body(events=[day, EVENT], voices=[VOICE]))

    def broken(_):
        raise RuntimeError("HTTP 500")
    out = mc.run(tmp_path, dt.datetime(2026, 12, 25, 8, 0, tzinfo=dt.timezone.utc), broken)
    assert out["events"]["rows"] == [day, EVENT] and out["voices"]["rows"] == [VOICE] and out["last"] is None
    out = mc.run(tmp_path, dt.datetime(2026, 12, 26, 0, 0, tzinfo=dt.timezone.utc), broken)
    assert out["events"]["rows"] == [EVENT] and out["voices"]["rows"] == []


def test_a_move_alert_is_not_a_card_and_the_other_way_round(tmp_path):
    from models import move_alerts as ma
    assert go(tmp_path, "```json\n{\"schema\": \"cpx-muse-alert/1\"}\n```")["last"] is None
    assert ma.run(tmp_path, NOW, lambda _: [("1", POSTED, body(events=[EVENT]))]) is None


def test_the_example_of_the_guide_is_accepted():
    guide = (Path(__file__).resolve().parents[1] / "docs/muse-cards.md").read_text()
    assert all(f"`{x}`" in guide for x in (*mc.TOPICS, *mc.OFFICIAL, *mc.NEWS))
    example = guide[guide.index("```json"):]
    lists, problems = mc.parse(example[:example.index("```", 8) + 3], POSTED)
    assert lists is None and problems == []


def test_the_hourly_run_cannot_be_stopped_by_the_cards():
    jobs = yaml.safe_load((Path(__file__).resolve().parents[1] / ".github/workflows/collect.yml").read_text())["jobs"]
    step = next(s for s in jobs["collect"]["steps"] if "models.muse_cards run" in s.get("run", ""))
    assert step["continue-on-error"] is True and step["timeout-minutes"] <= 2 and set(step["env"]) == {"GITHUB_TOKEN"}
