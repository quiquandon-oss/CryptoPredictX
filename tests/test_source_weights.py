"""Raw sources, daily weights and the S1 model. No network: a fake API serves made-up rows."""
import json
import math
import random
from pathlib import Path

import pytest

from models import source_weights as sw
from models.raw_sources import DAY, FREE_SIGNALS, HOUR, NO_SIGNAL, SIGNALS, Api, ApiError, Signal, tone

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
        return list(self.rows or [{"id": k, "status": "ok"} for k in SIGNALS])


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
    assert set(row) == {*SIGNALS, *FREE_SIGNALS, "etfflows"}


def noise_rows(seed, n=640, true=0.0, keep=lambda i, rng: True):
    """Overlapping 24 h targets (4 steps) and an independent, slow-moving forecast. `keep` removes origins."""
    rng, gaps = random.Random(seed), random.Random(-1 - seed)
    move, x, out = [rng.gauss(0, 1) for _ in range(n + sw.OVERLAP)], 0.0, []
    for i in range(n):
        y = sum(move[i:i + sw.OVERLAP]) / 2
        x = 0.8 * x + 0.6 * rng.gauss(0, 1)
        if keep(i, gaps):
            out.append((i * sw.STEP, x + true * y, y))
    return out


def test_skill_is_a_pearson_correlation_with_a_correct_false_pass_rate():
    rows = noise_rows(1, true=0.3)
    r, p = sw.skill_test(rows)
    n = len(rows)
    mx, my = sum(a for _, a, _ in rows) / n, sum(b for _, _, b in rows) / n
    pearson = sum((a - mx) * (b - my) for _, a, b in rows) / math.sqrt(sum((a - mx) ** 2 for _, a, _ in rows) * sum((b - my) ** 2 for _, _, b in rows))
    assert r == pytest.approx(pearson) and p < 0.01
    # Adding a constant to all forecasts must change nothing (it did with the old formula).
    assert sw.skill_test([(t, a + 5, b) for t, a, b in rows]) == pytest.approx((r, p))
    assert sw.skill_test([(t, 1.0, b) for t, _, b in rows]) == (0.0, 1.0)


GAPS = {"complete": lambda i, rng: True, "random 30% missing": lambda i, rng: rng.random() > 0.3, "random 70% missing": lambda i, rng: rng.random() > 0.7,
        "weekends missing": lambda i, rng: i // 4 % 7 < 5, "one a day": lambda i, rng: i % 4 == 0, "three weeks missing": lambda i, rng: not 200 <= i < 284,
        "4 days on, 10 days off": lambda i, rng: i // 4 % 14 < 4}


@pytest.mark.parametrize("name", GAPS)
def test_useless_sources_pass_about_5_percent_of_the_time_also_with_missing_origins(name):
    passes = sum(sw.skill_test(noise_rows(seed, keep=GAPS[name]))[1] < 0.05 for seed in range(400))
    assert passes <= 36                                     # 5% of 400 is 20; 36 is far outside chance
    assert passes >= 2                                      # and the test is not blind


def test_the_distance_between_samples_is_real_time_and_not_the_place_in_the_list():
    # Same values twice. In `far`, every sample is more than LAGS steps from the next: no pair may be treated as overlapping.
    near = noise_rows(5, n=80, true=0.5)
    far = [(t * (sw.LAGS + 1), a, b) for t, a, b in near]
    r, p = sw.skill_test(far)
    n = len(far)
    ma, mb = sum(a for _, a, _ in far) / n, sum(b for _, _, b in far) / n
    sa, sb = math.sqrt(sum((a - ma) ** 2 for _, a, _ in far) / n), math.sqrt(sum((b - mb) ** 2 for _, _, b in far) / n)
    e = [(a - ma) / sa * (b - mb) / sb - r * (((a - ma) / sa) ** 2 + ((b - mb) / sb) ** 2) / 2 for _, a, b in far]
    t = r / math.sqrt(max(sum(x * x for x in e) / n, 1 - r * r) / n)
    df = n / sw.OVERLAP - 2
    assert p == pytest.approx(math.erfc(t * (1 - 1 / (4 * df)) / math.sqrt(1 + t * t / (2 * df)) / math.sqrt(2)) / 2)
    assert sw.skill_test(near)[0] == pytest.approx(r) and sw.skill_test(near)[1] != pytest.approx(p)
    # A shift in time changes nothing, and one missing origin leaves all other distances as they are.
    assert sw.skill_test([(t + 7 * sw.STEP, a, b) for t, a, b in near]) == pytest.approx(sw.skill_test(near))


def test_a_pass_gets_harder_when_more_sources_are_tested():
    assert sw.survivors({"a": 0.03}) == {"a"}
    assert sw.survivors({"a": 0.03, **{f"n{i}": 0.5 for i in range(31)}}) == set()
    assert sw.survivors({"a": 0.001, "b": 0.02, "c": 0.9}) == {"a", "b"}
    assert sw.survivors({}) == set()


def test_the_test_forecasts_never_learn_from_unfinished_ones():
    rng = random.Random(3)
    z = {i * sw.STEP: rng.gauss(0, 1) for i in range(130) if i % 17}          # with gaps
    y = {t: rng.gauss(0, 1) for t in z}
    slow = []
    for t in sorted(z):
        done = [(z[u], y[u]) for u in z if u + sw.TARGET <= t]
        if len(done) >= sw.MIN_TRAIN:
            slow.append((t, sw.fit(done) * z[t], y[t]))
    assert sw.walk(z, y) == [(t, pytest.approx(a), b) for t, a, b in slow]
    # An outcome that was still open at the last test origin changes no forecast.
    last = max(z)
    changed = {t: v if t + sw.TARGET <= last else 99.0 for t, v in y.items()}
    assert [a for _, a, _ in sw.walk(z, changed)] == [a for _, a, _ in sw.walk(z, y)]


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


def test_every_source_of_the_raw_api_has_a_signal_or_a_reason():
    # The ids of RAW_SOURCES in PulseWorker/cpx-raw.js, 24 Dec 2026.
    api = """btc funding longshort hypefunding open_interest okx_liquidations deribit_dvol deribit_options oil usd gold yield10y yield2y
        nasdaq sp500 ninemag strc global coinmarketcap onchain usdt_supply fng foufi cryptonews macrogeo geopolitics regulatory decrypt
        cryptoslate sec_press cftc_press fed_press ecb_press mstr_8k sosovalue bitcoinmagazine gdelt_geo_shock binance_liquidation_sample""".split()
    assert len(api) == 38 and not set(SIGNALS) & set(NO_SIGNAL) and {*SIGNALS, *NO_SIGNAL} == set(api)
    table = (Path(__file__).resolve().parents[1] / "docs" / "QUI-66-PULSEWORKER-SOURCE-MATRIX.md").read_text().split("Everything below is history")[0]
    assert [k for k in api if f"`{k}`" not in table] == []


def test_foufi_uses_opinion_sectors_and_summary():
    value = SIGNALS["foufi"][0]
    full = {"coin_scores": {"BTC": -1, "ETH": 2}, "opinion": "bullish", "macro_lean": "bearish", "micro_lean": "neutral", "tradfi_lean": "neutral",
            "summary": "Bitcoin jumps on strong inflows. Traders wait. Stocks rally!", "title": "crash"}
    assert value(full) == pytest.approx((-0.5 - 1 / 3 + 2 / 3) / 3)
    assert value({**full, "coin_scores": {}}) == pytest.approx((1 - 1 / 3 + 2 / 3) / 3)
    assert value({"opinion": "bearish", "summary": None}) == -1
    assert value({"title": "Bitcoin rally", "opinion": None}) is None


def test_coinmarketcap_and_filings_signals():
    cap = lambda t, v: {"t": t, "observed_at": t, "values": {"total_market_cap": v}}
    s = Signal("coinmarketcap", [cap(0, 100.0), cap(DAY, 110.0)])
    assert s.at(DAY) == pytest.approx(math.log(1.1)) and s.at(DAY + 9 * HOUR) is None
    # Three old filings found together on day 10, then a new one filed on day 11 and seen 6 h later.
    filing = lambda seen, filed, n: {"t": seen, "observed_at": filed, "values": {"titles": [f"8-K {n}"]}}
    m = Signal("mstr_8k", [filing(10 * DAY, d * DAY, d) for d in (1, 2, 9)] + [filing(11 * DAY + 6 * HOUR, 11 * DAY, 4)])
    assert [m.at(t) for t in (9 * DAY, 10 * DAY, 11 * DAY, 11 * DAY + 6 * HOUR, 13 * DAY, 20 * DAY)] == [None, 1, 1, 2, 1, 0]


def test_a_source_that_the_api_calls_stale_is_never_used(tmp_path):
    root, data = ledger(tmp_path), world()
    weights = sw.assess(root, "BTC", FakeApi(data), NOW)
    assert sw.forecast(root, "BTC", FakeApi(data, [{"id": "oil", "status": "stale"}]), weights, NOW).endswith("(all stale)")
    assert sw.forecast(ledger(tmp_path / "b"), "BTC", FakeApi(data, broken={"latest"}), weights, NOW).endswith("(all stale)")


def test_tone():
    assert tone(["Bitcoin rally as inflows surge", "Exchange hacked", "Nothing"]) == 0
    assert tone([]) is None
