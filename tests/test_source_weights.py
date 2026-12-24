"""Raw sources, daily weights and the S1 model. No network: a fake API serves made-up rows."""
import json
import math
import random

import pytest

from models import source_weights as sw
from models.raw_sources import DAY, HOUR, SIGNALS, Api, ApiError, Signal, tone

NOW = sw.ms("2026-12-24T08:09:00Z")
END = NOW - NOW % HOUR


def world(seed=1, lead=0.6):
    """Bitcoin follows `oil` with a 24 h delay (when lead > 0); every other source is noise."""
    rng, n = random.Random(seed), 185 * 24
    start = END - n * HOUR
    oil, btc, noise = [0.0], [10.0], [0.0]
    for i in range(1, n + 1):
        oil.append(oil[-1] + rng.gauss(0, 0.004))
        noise.append(noise[-1] + rng.gauss(0, 0.004))
        pull = lead * (oil[i - 24] - oil[i - 25]) if i > 25 else 0
        btc.append(btc[-1] + pull + rng.gauss(0, 0.002))
    at = lambda xs: [{"t": start + i * HOUR, "observed_at": start + i * HOUR, "values": {"price": math.exp(x)}} for i, x in enumerate(xs)]
    return {"btc": at(btc), "oil": at(oil), "gold": at(noise)}


class FakeApi:
    def __init__(self, data, latest=(), broken=()):
        self.data, self.rows, self.broken, self.asked = data, latest, broken, []

    def history(self, source, start, end):
        self.asked.append(source)
        if source in self.broken:
            raise ApiError("raw source API answered HTTP 502")
        return [r for r in self.data.get(source, []) if start <= r["observed_at"] <= end]

    def latest(self):
        if "latest" in self.broken:
            raise ApiError("raw source API answered HTTP 503")
        return list(self.rows)


def ledger(tmp_path, origin=END):
    base = {"origin_ms": origin, "horizon": "24h", "model": "B1-class-prior", "probs": [0.3, 0.3, 0.4], "k": 0.4, "sigma": 0.01,
            "band": 0.01, "n_train": 100, "n_bars": 96, "target_utc": "x"}
    sw.append(tmp_path / "forecasts" / "BTC" / "2026-12.jsonl", [base])
    return tmp_path


def read(path):
    return [json.loads(line) for f in sorted(path.glob("*.jsonl")) for line in f.read_text().splitlines()]


def run(root, api, now=NOW):
    return sw.main(["x", "run", str(root), "BTC"], api=api, clock=lambda: now)


def by_id(row):
    return {s["id"]: s for s in row["sources"]}


def test_a_useful_source_gets_the_weight_and_noise_does_not(tmp_path):
    row = by_id(sw.assess(tmp_path, "BTC", FakeApi(world()), NOW))
    assert row["oil"]["weight"] == sw.MAX_WEIGHT and row["oil"]["link"] > 0
    assert row["gold"]["weight"] == 0 and row["gold"]["reason"] == "no proven help"
    assert row["foufi"]["weight"] == 0 and row["foufi"]["reason"] == "not enough history yet"
    assert set(row) == {*SIGNALS, "etfflows"}


def test_pure_noise_rarely_gets_a_weight():
    grid = list(range(END - 180 * DAY, END, sw.STEP))
    hits = 0
    for seed in range(20):
        data = world(seed, lead=0)
        y = sw.targets(sw.Prices(data["btc"]), [t - t % sw.STEP for t in grid], NOW)
        hits += sw.assess_source(Signal("oil", data["oil"]), y, sorted(y))["raw_weight"] > 0
    assert hits <= 7


def test_the_test_forecasts_never_learn_from_unfinished_ones(monkeypatch):
    data = world()
    y = sw.targets(sw.Prices(data["btc"]), [t for t in range(END - 178 * DAY - (END - 178 * DAY) % sw.STEP, END, sw.STEP)], NOW)
    calls = []
    real = sw.fit
    monkeypatch.setattr(sw, "fit", lambda pairs: calls.append(len(pairs)) or real(pairs))
    out = sw.assess_source(Signal("oil", data["oil"]), y, sorted(y))
    walk = calls[:-1]
    # At each test origin the 4 newest samples (24 h) are still open, so training grows from 40 and stops 4 short of the end.
    assert walk == list(range(sw.MIN_TRAIN, sw.MIN_TRAIN + out["n_test"]))
    assert calls[-1] - walk[-1] == sw.OVERLAP


def test_changing_the_future_changes_no_past_signal():
    rows = world()["oil"]
    cut = END - 20 * DAY
    changed = [r if r["t"] <= cut else {**r, "values": {"price": 999.0}} for r in rows]
    a, b = Signal("oil", rows), Signal("oil", changed)
    for t in range(cut - 10 * DAY, cut + 1, sw.STEP):
        assert sw.zscore(a, t, {}) == sw.zscore(b, t, {}) is not None


def test_a_signal_uses_the_time_a_value_was_usable_and_goes_missing_when_stale():
    row = lambda t, seen, v: {"t": seen, "observed_at": t, "values": {"value": v}}
    s = Signal("fng", [row(0, 5 * HOUR, 10), row(DAY, DAY + 5 * HOUR, 20), row(DAY, DAY + 9 * HOUR, 20)])
    assert [s.at(t) for t in (4 * HOUR, 5 * HOUR, DAY + 4 * HOUR, DAY + 5 * HOUR)] == [None, 10, 10, 20]
    assert s.at(DAY + 5 * HOUR + 37 * HOUR) is None


@pytest.mark.parametrize("raw,want", [
    ({"a": 1, "b": 1, "c": 1, "d": 0}, [0.3333, 0.3333, 0.3333, 0]), ({"a": 9, "b": 1, "c": 1}, [0.4, 0.3, 0.3]),
    ({"a": 1}, [0.4]), ({"a": 9, "b": 1}, [0.4, 0.4]), ({"a": 0}, [0])])
def test_weights_sum_to_one_with_a_limit_per_source(raw, want):
    assert list(sw.scale(raw).values()) == want


def test_one_assessment_a_day_then_every_hour_uses_it(tmp_path):
    root, api = ledger(tmp_path), FakeApi(world())
    run(root, api)
    first = read(root / "features" / "source-weights" / "BTC")
    row = [f for f in read(root / "forecasts" / "BTC") if f["model"] == sw.MODEL]
    assert len(first) == 1 and len(row) == 1
    assert abs(sum(row[0]["probs"]) - 1) < 1e-6 and row[0]["probs"][2] == 0.4 and row[0]["probs"][0] != 0.3
    assert row[0]["sources_used"] == ["oil"] and row[0]["source_weights_computed_at"] == first[0]["computed_at"]
    api.asked.clear()
    run(root, api)                                          # same hour again: nothing new
    assert api.asked == [] and len(read(root / "forecasts" / "BTC")) == 2
    run(root, api, NOW + DAY)                               # next day: a new assessment
    assert [w["day"] for w in read(root / "features" / "source-weights" / "BTC")] == ["2026-12-24", "2026-12-25"]


def test_no_guess_when_nothing_helps_or_all_is_stale(tmp_path):
    root = ledger(tmp_path / "a")
    run(root, FakeApi({**world(), "oil": []}))
    assert read(root / "events")[0]["reason"] == "no source has proven help in today's assessment"
    root, data = ledger(tmp_path / "b"), world()
    weights = sw.assess(root, "BTC", FakeApi(data), NOW)
    data["oil"] = [r for r in data["oil"] if r["t"] < END - 6 * HOUR]
    sw.forecast(root, "BTC", FakeApi(data), weights, NOW)
    sw.forecast(root, "BTC", FakeApi(data), weights, NOW)
    assert [e["reason"] for e in read(root / "events")] == ["every source with a weight is stale"]
    assert sw.forecast(root, "BTC", FakeApi(data), weights, NOW + 3 * DAY).startswith("origin is older")


def test_a_failed_assessment_keeps_the_last_one_for_48_hours_only(tmp_path):
    root, data = ledger(tmp_path), world()
    old = sw.assess(root, "BTC", FakeApi(data), NOW - DAY)
    sw.append(root / "features" / "source-weights" / "BTC" / "2026-12.jsonl", [old])
    run(root, FakeApi(data, broken={"btc"}))
    assert [f["model"] for f in read(root / "forecasts" / "BTC")][-1] == sw.MODEL
    assert sw.forecast(ledger(tmp_path / "c"), "BTC", FakeApi(data), {**old, "computed_at": "2026-12-22T08:00:00Z"}, NOW).startswith("NO_PREDICTION")


def test_one_broken_source_does_not_stop_the_others(tmp_path):
    row = by_id(sw.assess(tmp_path, "BTC", FakeApi(world(), broken={"foufi", "funding"}), NOW))
    assert row["oil"]["weight"] > 0 and row["funding"]["reason"] == "raw source API answered HTTP 502"


def test_monitor_data_has_status_and_weight_but_no_raw_value(tmp_path):
    latest = [{"id": "oil", "provider": "Hyperliquid", "group": "Macro", "status": "ok", "reason": "", "observed_at": END, "checked_at": END, "values": {"markPx": 77.123}},
              {"id": "sosovalue", "provider": "SoSoValue", "group": "News", "status": "weird", "reason": "No API key", "observed_at": None, "checked_at": None, "values": None}]
    root = ledger(tmp_path)
    run(root, FakeApi(world(), latest))
    (root / "summary.json").write_text('{"generated_at":"x"}')
    sw.main(["x", "status", str(root), "BTC"], api=FakeApi({}, latest), clock=lambda: NOW)
    text = (root / "summary.json").read_text()
    rows = json.loads(text)["sources"]["rows"]
    assert "77.123" not in text and json.loads(text)["generated_at"] == "x"
    assert rows[0] == {"id": "oil", "provider": "Hyperliquid", "group": "Macro", "status": "ok", "reason": "", "last_data_utc": "2026-12-24T08:00:00Z", "weight": 0.4}
    assert rows[1]["status"] == "stale"
    sw.main(["x", "status", str(root), "BTC"], api=FakeApi({}, broken={"latest"}), clock=lambda: NOW)
    assert json.loads((root / "summary.json").read_text())["sources"]["error"].endswith("503")


def test_api_client_pages_and_never_shows_the_token():
    import io
    import urllib.error
    pages = [{"ok": True, "schema_version": "context-api-v1", "rows": [1], "next": 50}, {"ok": True, "schema_version": "context-api-v1", "rows": [2], "next": None}]
    api = Api("https://w.test", "s" * 32, opener=lambda req, timeout: io.BytesIO(json.dumps(pages.pop(0)).encode()), sleep=lambda s: None)
    assert api.history("oil", 1, 99) == [1, 2]

    def denied(req, timeout):
        raise urllib.error.HTTPError(req.full_url, 401, "no", {}, None)
    with pytest.raises(ApiError) as e:
        Api("https://w.test", "s" * 32, opener=denied, sleep=lambda s: None).latest()
    assert str(e.value) == "raw source API answered HTTP 401"
    with pytest.raises(ApiError):
        Api("http://w.test", "s" * 32)


def test_tone():
    assert tone(["Bitcoin rally as inflows surge", "Exchange hacked", "Nothing"]) == 0
    assert tone([]) is None
