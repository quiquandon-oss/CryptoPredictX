"""Daily news recaps: only valid recaps from the right place are stored, once; a failure is always visible."""
import copy
import datetime as dt
import json
from pathlib import Path

import pytest
import yaml

from models import news_recap as nr

POSTED = dt.datetime(2026, 12, 25, 6, 31, tzinfo=dt.timezone.utc)
NOW = POSTED + dt.timedelta(minutes=40)
PART = {"score": 0.5, "confidence": 0.6, "links": ["https://example.com/a"]}
DATA = {"schema": nr.SCHEMA, "date": "2026-12-25", "cutoff_utc": "2026-12-25T06:30:00Z", "status": "ok",
        "sections": {"crypto": {**PART, "weight": 40}, "macro": {**PART, "score": -1, "weight": 40},
                     "micro": {**PART, "score": 0, "weight": 10}, "geopolitics": {**PART, "score": -2, "weight": 10}},
        "coins": {c: {**PART, "score": 2, "own_weight": 25 if c == "HYPE" else 0} for c in nr.COINS},
        "events_next_24h": [{"time_utc": "2026-12-25T08:00:00Z", "name": "Options expiry", "importance": 2}]}
CHATGPT_TEXT = "# News recap 2026-12-25\n\n## 1. Crypto — score 0.5\n- A fact ([source](https://example.com/a)).\n\n## HYPE — score 2\n- Coin fact.\n\n## Events in the next 24 hours\n- Not a fact.\n"
GROK_TEXT = "Title: News recap\n\n**Crypto (score for Bitcoin: +0.5)**\n\n* A fact. [https://example.com/a](<https://example.com/a>) (\\~05:08Z)\n  Why it matters: x\n\n**HYPE (score: +2)**\n\n* Coin fact.\n"


def body(data=DATA, text=CHATGPT_TEXT):
    return text + "\n```json\n" + json.dumps(data) + "\n```\n"


def changed(path, value):
    d = copy.deepcopy(DATA)
    at = d
    for k in path[:-1]:
        at = at[k]
    at[path[-1]] = value
    return d


def readers(chatgpt=(), grok=(), gemini=()):
    def make(v):
        def read(now):
            if isinstance(v, Exception):
                raise v
            return [(*c, None) if len(c) == 3 else c for c in v]
        return read
    return {"chatgpt": make(chatgpt), "grok": make(grok), "gemini": make(gemini)}


def test_a_valid_recap_gives_totals_and_plain_facts_in_both_styles():
    for text in (CHATGPT_TEXT, GROK_TEXT):
        r = nr.parse(body(text=text), POSTED)
        assert r["totals"] == {"BTC": -0.4, "ETH": -0.4, "SOL": -0.4, "LINK": -0.4, "HYPE": 0.2}
        assert r["sections"]["crypto"]["facts"][0].startswith("A fact") and "http" not in r["sections"]["crypto"]["facts"][0]
        assert r["coins"]["HYPE"]["facts"] == ["Coin fact."] and r["sections"]["macro"]["facts"] == []


@pytest.mark.parametrize("path,value", [
    (("schema",), "cpx-news-recap/1"), (("date",), "2026-12-24"), (("cutoff_utc",), "2026-12-24T06:00:00Z"),
    (("cutoff_utc",), "2026-12-25T07:00:00Z"), (("status",), "fine"), (("sections", "crypto", "score"), 2.5),
    (("sections", "crypto", "score"), True), (("sections", "crypto", "score"), "1"), (("sections", "crypto", "weight"), 50),
    (("sections", "crypto", "confidence"), 60), (("coins", "ETH", "own_weight"), -1), (("coins",), {}), (("sections",), None),
    (("events_next_24h",), [{"name": "x", "time_utc": "tomorrow", "importance": 1}]),
    (("events_next_24h",), [{"name": "me@example.com", "time_utc": "2026-12-25T08:00:00Z", "importance": 1}])])
def test_a_wrong_data_block_is_rejected(path, value):
    with pytest.raises(nr.Rejected):
        nr.parse(body(changed(path, value)), POSTED)


def test_easy_texts_are_optional_and_stored_as_plain_text():
    r = nr.parse(body(), POSTED)
    assert not any({"title", "simple"} & set(x) for x in (*r["sections"].values(), *r["coins"].values()))
    d = changed(("sections", "crypto", "title"), "**Bitcoin** [rises](https://example.com/a)")
    d["coins"]["HYPE"]["simple"] = "A `calm` day."
    r = nr.parse(body(d), POSTED)
    assert r["sections"]["crypto"]["title"] == "Bitcoin rises" and r["coins"]["HYPE"]["simple"] == "A calm day."
    assert "simple" not in r["sections"]["crypto"] and "title" not in r["coins"]["HYPE"]


@pytest.mark.parametrize("name,other,limit", [("title", "simple", 80), ("simple", "title", 200)])
def test_an_unusable_easy_text_is_left_out_and_never_rejects_the_recap(name, other, limit):
    for value in (1, None, ["x"], "", "   ", "x" * (limit + 1), "See http://a.example", "See https://a.example", "See www.a.example", "Bad \ud800"):
        d = changed(("sections", "crypto", name), value)
        d["sections"]["crypto"][other] = "Fine"
        r = nr.parse(body(d), POSTED)
        part = r["sections"]["crypto"]
        assert r["status"] == "ok" and name not in part and part[other] == "Fine"
    assert nr.parse(body(changed(("coins", "ETH", name), "x" * limit)), POSTED)["coins"]["ETH"][name] == "x" * limit


def test_an_email_address_in_a_title_rejects_the_recap():
    with pytest.raises(nr.Rejected):
        nr.parse(body(changed(("sections", "crypto", "title"), "Ask me@example.com")), POSTED)


def test_other_text_is_rejected_and_only_https_links_are_kept():
    for text in ("hello", "```json\n{bad\n```", body() + body(), "```json\nNaN\n```", "```json\n[]\n```"):
        with pytest.raises(nr.Rejected):
            nr.parse(text, POSTED)
    d = changed(("sections", "crypto", "links"), ["javascript:alert(1)", "http://a.example/x", "https://ok.example/x", 'https://a.example/"x'])
    assert nr.parse(body(d), POSTED)["sections"]["crypto"]["links"] == ["https://ok.example/x"]


def test_each_recap_is_stored_once_and_the_newest_one_of_the_day_is_shown(tmp_path):
    (tmp_path / "summary.json").write_text('{"asset": "BTC"}')
    file, first, grok = tmp_path / "context/news/2026-12.jsonl", ("1", POSTED, body()), [("g", POSTED, body(text=GROK_TEXT))]
    shown = lambda: [(x["status"], x["recap"]["ref"]) for x in json.loads((tmp_path / "summary.json").read_text())["news"]["rows"][:2]]
    nr.run(tmp_path, NOW, readers([first], grok))
    before = file.read_bytes()
    nr.run(tmp_path, NOW + dt.timedelta(hours=1), readers([first], grok))
    assert file.read_bytes() == before and shown() == [("ok", "1"), ("ok", "g")]
    later = POSTED + dt.timedelta(hours=5)
    again = {**changed(("sections", "crypto", "score"), 2), "cutoff_utc": nr.iso(later)}
    for hours in (6, 7):                                     # stored once, also when it is read again
        nr.run(tmp_path, POSTED + dt.timedelta(hours=hours), readers([("2", later, body(again)), first], grok))
        assert [(x["source"], x["ref"], x["date"]) for x in nr.stored(tmp_path)] == [
            ("chatgpt", "1", "2026-12-25"), ("grok", "g", "2026-12-25"), ("chatgpt", "2", "2026-12-25")]
        assert file.read_bytes().startswith(before) and shown() == [("ok", "2"), ("ok", "g")]
    s = json.loads((tmp_path / "summary.json").read_text())
    assert s["asset"] == "BTC" and s["news"]["rows"][0]["recap"]["sections"]["crypto"]["score"] == 2


def github(*comments):
    app = {"slug": nr.CHATGPT_APP}
    rows = [{"id": i, "created_at": t, "updated_at": t, "body": b, "performed_via_github_app": app} for i, t, b in comments]
    return {"chatgpt": lambda now: nr.read_chatgpt(now, {}, lambda *a: rows), "grok": lambda now: [], "gemini": lambda now: []}


def linear(*comments):
    nodes = [{"id": i, "createdAt": t, "editedAt": None, "body": b} for i, t, b in comments]
    reply = {"data": {"issue": {"comments": {"nodes": nodes}}}}
    return {"chatgpt": lambda now: [], "grok": lambda now: nr.read_grok(now, {"CPX_LINEAR_READ_KEY": "k"}, lambda *a: reply), "gemini": lambda now: []}


def check_shown(path, readers, row, old, new, first=None):
    if first:                                                # the older one alone, in an earlier run
        nr.run(path, NOW, first)
    for hours in (1, 2, 3):
        shown = nr.run(path, NOW + dt.timedelta(hours=hours), readers)["rows"][row]
        assert (shown["status"], shown["recap"]["ref"]) == ("ok", str(new))
    assert [x["ref"] for x in nr.stored(path)] == [str(old), str(new)]


@pytest.mark.parametrize("old,new", [(998, 999), (999, 1000)])
@pytest.mark.parametrize("newest_first", [True, False])
@pytest.mark.parametrize("together", [True, False])
def test_the_later_chatgpt_recap_of_the_same_second_is_shown(tmp_path, old, new, newest_first, together):
    a, b = (old, nr.iso(POSTED), body()), (new, nr.iso(POSTED), body())
    check_shown(tmp_path, github(*([b, a] if newest_first else [a, b])), 0, old, new, None if together else github(a))


@pytest.mark.parametrize("old,new", [("a", "b"), ("b", "a")])     # the ids say nothing about time
@pytest.mark.parametrize("ms", ["000", "400"])                    # the same millisecond, or 400 ms later
@pytest.mark.parametrize("newest_first", [True, False])
@pytest.mark.parametrize("together", [True, False])
def test_the_later_grok_recap_of_the_same_moment_is_shown(tmp_path, old, new, ms, newest_first, together):
    second = nr.iso(POSTED)[:-1]
    a, b = (old, second + ".000Z", body()), (new, f"{second}.{ms}Z", body())
    other = ("note", nr.iso(POSTED - dt.timedelta(hours=1)), "an older note on the page")
    order = [b, a, other] if newest_first else [other, a, b]
    check_shown(tmp_path, linear(*order), 1, old, new, None if together else linear(other, a))


def test_two_linear_comments_alone_in_one_millisecond_are_read_as_newest_first(tmp_path):
    t = nr.iso(POSTED)
    check_shown(tmp_path, linear(("a", t, body()), ("b", t, body())), 1, "b", "a")


def test_a_later_failure_note_does_not_hide_the_good_recap_of_the_day(tmp_path):
    later = POSTED + dt.timedelta(hours=2)
    note = {"schema": nr.SCHEMA, "date": "2026-12-25", "cutoff_utc": nr.iso(later), "status": "failed", "sections": {}, "coins": {}}
    row = nr.run(tmp_path, POSTED + dt.timedelta(hours=3), readers([("1", POSTED, body()), ("2", later, body(note))]))["rows"][0]
    assert (row["status"], row["recap"]["ref"], len(nr.stored(tmp_path))) == ("ok", "1", 1)
    # The other way round: a good recap replaces the note of the morning.
    good = {**changed(("status",), "ok"), "cutoff_utc": nr.iso(later)}
    early = {**note, "cutoff_utc": nr.iso(POSTED)}
    row = nr.run(tmp_path / "b", POSTED + dt.timedelta(hours=3), readers([("1", POSTED, body(early)), ("2", later, body(good))]))["rows"][0]
    assert (row["status"], row["recap"]["ref"]) == ("ok", "2")


def test_a_failure_is_visible_and_never_stops_the_other_writer(tmp_path):
    good = [("1", POSTED, body())]
    rows = nr.run(tmp_path, NOW, readers(good, RuntimeError("HTTP 401")))["rows"][:2]
    assert [(x["status"], x["reason"]) for x in rows] == [("ok", ""), ("stale", "HTTP 401")]
    assert nr.run(tmp_path, NOW, readers(good, KeyError("secret text")))["rows"][1]["reason"] == "KeyError"
    assert nr.run(tmp_path, POSTED + dt.timedelta(hours=27), readers())["rows"][0]["reason"] == "No recap in the last 26 hours"
    bad = [("1", POSTED, body(changed(("sections", "crypto", "weight"), 99)))]
    assert nr.run(tmp_path / "b", NOW, readers(bad))["rows"][0]["reason"] == "Recap not accepted: section weights do not add up to 100"
    failed = {"schema": nr.SCHEMA, "date": "2026-12-25", "cutoff_utc": "2026-12-25T06:30:00Z", "status": "failed", "sections": {}, "coins": {}}
    assert nr.run(tmp_path / "c", NOW, readers([("1", POSTED, body(failed))]))["rows"][0]["reason"] == "The writer could not read the news"


@pytest.mark.parametrize("problem,reason", [
    (RuntimeError("Linear key is not set"), "Linear key is not set"), (RuntimeError("HTTP 502"), "HTTP 502"), (TimeoutError(), "TimeoutError")])
def test_a_failed_read_is_stale_also_when_a_fresh_recap_is_stored(tmp_path, problem, reason):
    good = [("1", POSTED, body())]
    assert [x["status"] for x in nr.run(tmp_path, NOW, readers(good, good))["rows"][:2]] == ["ok", "ok"]
    rows = nr.run(tmp_path, NOW + dt.timedelta(hours=1), readers(good, problem))["rows"][:2]
    assert [(x["status"], x["reason"]) for x in rows] == [("ok", ""), ("stale", reason)]
    assert rows[1]["recap"]["ref"] == "1"                    # the last recap stays visible
    assert [x["status"] for x in nr.run(tmp_path, NOW + dt.timedelta(hours=2), readers(good, good))["rows"][:2]] == ["ok", "ok"]


def test_a_broken_new_recap_is_stale_but_a_second_comment_of_the_same_day_is_not(tmp_path):
    good, broken = ("1", POSTED, body()), body(changed(("status",), "fine"))
    same_day = ("2", POSTED + dt.timedelta(minutes=5), broken)
    assert nr.run(tmp_path, NOW, readers([good, same_day]))["rows"][0]["status"] == "ok"
    next_day = ("3", POSTED + dt.timedelta(days=1), broken.replace("2026-12-25", "2026-12-26"))
    row = nr.run(tmp_path, POSTED + dt.timedelta(hours=25), readers([good, next_day]))["rows"][0]
    assert (row["status"], row["reason"]) == ("stale", "Recap not accepted: bad status")


def test_the_page_gives_the_source_and_the_writing_app_is_stored(tmp_path):
    nr.run(tmp_path, NOW, readers([("1", POSTED, body(), nr.CHATGPT_APP)], [("g", POSTED, body(), "oauthClient:abc")]))
    assert [(x["source"], x["app"]) for x in nr.stored(tmp_path)] == [("chatgpt", nr.CHATGPT_APP), ("grok", "oauthClient:abc")]
    assert nr._app({"type": "oauthClient", "id": "a b@c.d"}) is None and nr._app(None) is None


def test_chatgpt_only_from_its_app_and_not_edited():
    c = {"id": 1, "created_at": "2026-12-25T06:31:00Z", "updated_at": "2026-12-25T06:31:00Z", "body": "x", "performed_via_github_app": {"slug": nr.CHATGPT_APP}}
    rows = [c, {**c, "id": 2, "performed_via_github_app": None}, {**c, "id": 3, "performed_via_github_app": {"slug": "claude"}}, {**c, "id": 4, "updated_at": "2026-12-25T07:00:00Z"}]
    assert [x[0] for x in nr.read_chatgpt(NOW, {}, lambda *a: rows)] == ["1"]


def test_grok_needs_the_key_ignores_edits_and_only_reads():
    with pytest.raises(RuntimeError, match="Linear key is not set"):
        nr.read_grok(NOW, {}, lambda *a: {})
    sent = []
    n = {"id": "a", "body": "x", "createdAt": "2026-12-25T06:31:00.123Z", "editedAt": None}
    reply = {"data": {"issue": {"comments": {"nodes": [n, {**n, "id": "b", "editedAt": "2026-12-25T07:00:00Z"}]}}}}
    assert [x[0] for x in nr.read_grok(NOW, {"CPX_LINEAR_READ_KEY": "k\n"}, lambda *a: sent.append(a) or reply)] == ["a"]
    assert sent[0][1] == {"Authorization": "k"} and sent[0][2]["query"].startswith("query") and "mutation" not in nr.LINEAR_QUERY
    with pytest.raises(RuntimeError, match="did not return"):
        nr.read_grok(NOW, {"CPX_LINEAR_READ_KEY": "k"}, lambda *a: {"errors": [{"message": "secret"}]})


def test_gemini_has_its_own_page_and_only_a_comment_with_its_title_counts():
    titles = {"real": "# Gemini news recap\n", "test": "# TEST Gemini news recap\n", "talk": "[Claude] The dry run gave:\n# Gemini news recap\n", "none": ""}
    nodes = [{"id": k, "createdAt": nr.iso(POSTED + dt.timedelta(seconds=i)), "editedAt": None, "body": body(text=t)} for i, (k, t) in enumerate(titles.items())]
    nodes += [{**nodes[0], "id": "edited", "editedAt": nr.iso(NOW)}, {**nodes[0], "id": "empty", "body": ""}]
    sent = []
    http = lambda *a: sent.append(a[2]["variables"]["page"]) or {"data": {"issue": {"comments": {"nodes": nodes}}}}
    assert [x[0] for x in nr.read_gemini(NOW, {"CPX_LINEAR_READ_KEY": "k"}, http)] == ["real"]
    nr.read_grok(NOW, {"CPX_LINEAR_READ_KEY": "k"}, http)
    assert sent == ["QUI-87", "QUI-83"]
    with pytest.raises(RuntimeError, match="Linear key is not set"):
        nr.read_gemini(NOW, {}, http)


def test_gemini_is_the_third_writer_and_its_failure_never_stops_the_others(tmp_path):
    good = [("1", POSTED, body())]
    assert tuple(nr.READERS) == nr.SOURCES
    rows = nr.run(tmp_path, NOW, readers(good, good, good))["rows"]
    assert [(x["source"], x["status"]) for x in rows] == [("chatgpt", "ok"), ("grok", "ok"), ("gemini", "ok")]
    rows = nr.run(tmp_path / "b", NOW, readers(good, good, RuntimeError("HTTP 502")))["rows"]
    assert [(x["status"], x["reason"]) for x in rows] == [("ok", ""), ("ok", ""), ("stale", "HTTP 502")]


def test_the_workflow_step_never_blocks_and_runs_after_the_report():
    steps = yaml.safe_load((Path(__file__).parents[1] / ".github/workflows/collect.yml").read_text())["jobs"]["collect"]["steps"]
    i = next(i for i, s in enumerate(steps) if "models.news_recap" in s.get("run", ""))
    assert steps[i]["continue-on-error"] is True and any("cpx-report" in s.get("run", "") for s in steps[:i])
    assert any(s.get("id") == "stage" for s in steps[i:])
