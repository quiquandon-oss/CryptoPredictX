"""Free Bitcoin signals. No network: a fake provider serves made-up bars."""
import json
import math
import urllib.error

import pytest

from models import free_sources as fs
from models import source_weights as sw
from models.raw_sources import DAY, FREE_SIGNALS, HOUR, SIGNALS, ApiError, Signal

NOW = sw.ms("2026-12-24T08:09:00Z")
END = NOW - NOW % HOUR


def bar(t, close=100.0, volume=1.0):
    return {"t": t, "c": str(close), "v": str(volume)}       # the provider gives numbers as text


def bars(n=60, end=END):
    """The last bar has just started at `end`: it is not finished."""
    return [bar(end - (n - i) * HOUR, 100 + i % 3, 1 + i) for i in range(n + 1)]


class V1:
    def __init__(self, age=0, broken=False):
        self.age, self.broken = age, broken

    def history(self, source, start, end):
        if self.broken:
            raise ApiError("raw source API answered HTTP 502")
        times = range(end - end % HOUR - 40 * HOUR, end + 1, HOUR)
        if source == "global":
            return [{"t": t - self.age, "observed_at": t - self.age, "values": {"total_market_cap_usd": 3e12, "btc_dominance_pct": 57.0}} for t in times]
        return [{"t": end, "observed_at": end, "values": {"price": 7.0}}]

    def latest(self):
        return [{"id": "oil", "status": "ok"}]


def free(rows=None, v1=None, fail=False):
    asked = []

    def get(url, body=None):
        asked.append(body["req"])
        if fail:
            raise ApiError("provider could not be read: HTTP 500")
        return rows if isinstance(rows, str) else json.dumps(bars() if rows is None else rows)
    api = fs.WithFree(v1 or V1(), lambda: NOW, get)
    api.asked = asked
    return api


def test_volume_and_volatility_come_from_the_24_finished_bars():
    data = bars(26)
    volume, volatility = fs.bars_24h(data[:-1], "btc_volume"), fs.bars_24h(data[:-1], "btc_volatility")
    assert [r["t"] for r in volume] == [END - HOUR, END]
    assert volume[-1]["values"]["value"] == sum(float(b["v"]) for b in data[2:26])
    closes = [float(b["c"]) for b in data[1:26]]
    assert volatility[-1]["values"]["value"] == pytest.approx(math.sqrt(sum(math.log(b / a) ** 2 for a, b in zip(closes, closes[1:]))))


def test_the_bar_that_is_not_finished_is_never_used():
    wild = bars()
    wild[-1] = bar(END, 9999, 1e9)
    for source in ("btc_volume", "btc_volatility"):
        assert free(wild).history(source, END - DAY, NOW) == free().history(source, END - DAY, NOW)


def test_a_later_bar_never_changes_an_earlier_value():
    """The value at T is the same when it is read at T and when it is read later."""
    T = END - 10 * HOUR
    changed = [b if b["t"] < T else bar(b["t"], 5000, 1e9) for b in bars()]
    for source in ("btc_volume", "btc_volatility"):
        old, new = (Signal(source, free(x).history(source, END - 2 * DAY, NOW)) for x in (bars(), changed))
        assert old.at(T) == new.at(T) is not None
        assert old.at(END) != new.at(END)


def test_a_missing_bar_gives_no_value_and_a_double_bar_counts_once():
    data = bars(30)[:-1]
    assert len(fs.bars_24h(data, "btc_volume")) == 6
    assert fs.bars_24h(data[:15] + data[16:], "btc_volume") == []
    moved = [{**b, "t": b["t"] + HOUR // 2} if i == 15 else b for i, b in enumerate(data)]      # one short and one long step
    assert fs.bars_24h(moved, "btc_volume") == fs.bars_24h(moved, "btc_volatility") == []
    assert fs.bars_24h(data + data[-3:], "btc_volume") == fs.bars_24h(data, "btc_volume")


def test_share_is_the_value_of_v1_with_the_times_of_v1():
    out = free().history("btc_share", END - DAY, END)
    assert out[-1] == {"t": END, "observed_at": END, "values": {"value": 57.0}}
    v1 = V1()
    v1.history = lambda *a: [{"t": END, "observed_at": END, "values": {"total_market_cap_usd": 3e12}}]
    assert Signal("btc_share", free(v1=v1).history("btc_share", END - DAY, END)).at(END) is None      # no share: no signal


def test_the_assessment_reads_enough_bars_and_asks_once_for_each_source():
    api = free()
    api.history("btc_volume", END - 180 * DAY, END)
    api.history("btc_volume", END - 180 * DAY, END)
    assert len(api.asked) == 1 and api.asked[0]["startTime"] == END - 180 * DAY - 25 * HOUR
    assert (api.asked[0]["endTime"] - api.asked[0]["startTime"]) / HOUR < 5000      # most bars the provider gives in one answer


def test_other_sources_still_come_from_v1():
    api = free()
    assert api.history("oil", 0, END)[0]["values"] == {"price": 7.0} and api.asked == []
    assert not set(FREE_SIGNALS) & set(SIGNALS) and set(fs.ABOUT) == set(FREE_SIGNALS)


def test_status_is_ok_with_new_data_and_has_no_value():
    rows = {s["id"]: s for s in free().latest()}
    assert set(rows) == {"oil", *FREE_SIGNALS}
    for k in FREE_SIGNALS:
        assert rows[k]["status"] == "ok" and rows[k]["observed_at"] == END
        assert set(rows[k]) == {"id", "provider", "group", "status", "reason", "observed_at"}


def test_status_is_stale_with_a_reason():
    old = {s["id"]: s for s in free(bars(end=END - 6 * HOUR)).latest()}
    assert old["btc_volume"]["status"] == "stale" and old["btc_volume"]["reason"] == "Provider data is too old"
    for wrong in ("no json", "null", "[1]", '[{"t": 1}]', "{}"):
        bad = {s["id"]: s for s in free(wrong).latest()}
        assert bad["btc_volume"]["status"] == "stale" and bad["btc_volume"]["reason"] and bad["btc_share"]["status"] == "ok"
    assert {s["id"]: s for s in free(v1=V1(age=9 * HOUR)).latest()}["btc_share"]["status"] == "stale"


def test_a_provider_that_fails_is_asked_once_and_the_others_continue():
    api = free(fail=True)
    rows = {s["id"]: s for s in api.latest()}
    assert len(api.asked) == 1 and rows["oil"]["status"] == rows["btc_share"]["status"] == "ok"
    assert rows["btc_volume"]["reason"] == rows["btc_volatility"]["reason"] == "provider could not be read: HTTP 500"
    down = free(v1=V1(broken=True))
    with pytest.raises(ApiError):
        down.history("btc_share", 0, END)
    assert down.history("btc_volume", END - DAY, END)


class Answer:
    def __enter__(self): return self
    def __exit__(self, *a): return False
    def read(self): return b"[]"


@pytest.mark.parametrize("code, tries", [(503, 2), (429, 2), (403, 1)])
def test_fetch_tries_twice_only_when_it_can_help(code, tries):
    asked = []

    def opener(request, timeout):
        asked.append(timeout)
        raise urllib.error.HTTPError(request.full_url, code, "", {}, None)
    with pytest.raises(ApiError, match=f"HTTP {code}"):
        fs.fetch("https://x.test", {}, opener, lambda s: None)
    assert asked == [12] * tries


def test_fetch_recovers_after_no_answer():
    answers = [TimeoutError(), Answer()]

    def opener(request, timeout):
        a = answers.pop(0)
        if isinstance(a, Exception):
            raise a
        return a
    assert fs.fetch("https://x.test", {}, opener, lambda s: None) == "[]"
