"""G5: the source inputs, the TimesFM part, the live check and the whole test program. Invented numbers only."""
import datetime as dt
import json
import math

import numpy as np
import pytest

from models import g5_history as g
from models import g5_inputs as gi
from models.challengers import class_probs
from research import g5_data, g5_test

UTC = dt.timezone.utc
N_DAYS = 900


def day_ms(i, hour=0):
    return g.ms(dt.datetime(2012, 1, 1, hour, tzinfo=UTC) + dt.timedelta(days=int(i)))


def series(seed, n=N_DAYS, weekdays=False):
    x = 100 * np.exp(np.cumsum(np.random.default_rng(seed).normal(0, .01, n)))
    if weekdays:
        x[[i for i in range(n) if (gi.FIRST_DAY + dt.timedelta(days=i)).weekday() > 4]] = np.nan
    return x


def raw(seed=0, n=N_DAYS):
    return {k: series(seed + i, n, v[1] == 1) for i, (k, v) in enumerate(gi.SOURCES.items())}


def test_change_and_mean_are_exact():
    x = np.arange(1.0, 41.0)
    assert gi.measured(x, "diff", 5)[10] == 5 and np.isnan(gi.measured(x, "diff", 5)[4])
    assert gi.measured(x, "log", 30)[35] == pytest.approx(math.log(36 / 6))
    assert gi.measured(x, "meanlog", 5)[10] == pytest.approx(np.log(x[6:11]).mean())
    zero = x.copy()
    zero[10] = 0                                              # zero is no value: the mean uses the other four days
    assert gi.measured(zero, "meanlog", 5)[10] == pytest.approx(np.log(x[6:10]).mean())


def test_a_missing_day_keeps_the_last_value_for_five_days():
    x = np.arange(1.0, 41.0)
    x[20:30] = np.nan
    c = gi.carried(x)
    assert (c[20:25] == 20).all() and np.isnan(c[25:30]).all() and c[30] == 31
    assert np.isnan(gi.measured(x, "meanlog", 30)[26])


def test_distance_uses_only_earlier_days_with_a_new_value():
    v = np.random.default_rng(1).normal(size=800)
    seen = np.arange(800) % 7 < 5
    d = 700
    w = v[d - 365:d][seen[d - 365:d]]
    assert gi.against_past(v, seen)[d] == pytest.approx(np.clip((v[d] - w.mean()) / w.std(ddof=1), -3, 3))
    assert np.isnan(gi.against_past(v, seen)[160]) and not np.isnan(gi.against_past(v, seen)[180])
    v[d] = 99
    assert gi.against_past(v, seen)[d] == 3


@pytest.mark.parametrize("name", list(gi.SOURCES))
def test_a_value_counts_from_its_hour_and_not_before(name):
    _, days, hours = gi.SOURCES[name]
    k, d = list(gi.SOURCES).index(name), 703
    while (gi.FIRST_DAY + dt.timedelta(days=d)).weekday() > 4:
        d += 1
    origins = np.array([day_ms(d + days, h) for h in (0, 6, 12, 18)] + [day_ms(d + days) - 6 * 3_600_000])
    a, b = raw(), raw()
    b[name][d:] *= 1.02
    x, y = (gi.source_inputs(r, origins)[0][:, 2 * k:2 * k + 2] for r in (a, b))
    usable = [h >= hours for h in (0, 6, 12, 18)] + [False]
    assert [(p != q).any() for p, q in zip(x, y)] == usable


def test_no_value_counts_as_zero_and_is_reported():
    r = raw()
    r["usdt_cap"][:] = np.nan
    x, missing = gi.source_inputs(r, np.array([day_ms(800), day_ms(850)]))
    k = 2 * list(gi.SOURCES).index("usdt_cap")
    assert x.shape == (2, 10) and (x[:, k:k + 2] == 0).all() and missing["usdt_cap_5"] == 1 and missing["eurusd_5"] == 0
    assert np.abs(x).max() <= 3


def test_timesfm_context_stops_at_a_gap():
    c = np.arange(1.0, 3001.0)
    assert len(gi.context(c, 2999)) == 1024 and gi.context(c, 2999)[-1] == 3000
    c[2600] = np.nan
    assert len(gi.context(c, 2999)) == 399 and gi.context(c, 2700) is None and gi.context(c, 100) is None


def test_live_check():
    rng = np.random.default_rng(3)
    past = rng.normal(.02, .1, 120 * 20)
    good = rng.normal(.02, .1, 120)
    r = gi.live_check(good, past, 30)
    assert r["pass"] and r["windows"] == 20
    means = [past[i:i + 120].mean() for i in range(0, 2400, 120)]
    assert r["s"] == pytest.approx(np.std(means, ddof=1)) and r["limit"] == pytest.approx(r["history"] - 1.96 * math.hypot(r["se"], r["s"]))
    assert not gi.live_check(good - .1, past, 30)["pass"]
    few = good.copy()
    few[:12] = np.nan
    assert gi.live_check(few, past, 30)["present"] == 108 and gi.live_check(few, past, 30)["why"] == ""
    few[12] = np.nan
    assert not gi.live_check(few, past, 30)["pass"]
    assert gi.live_check(good, past[:400], 30)["windows"] == 3
    assert gi.live_check(good, past[:300], 30) == {"pass": False, "why": "too few history windows", "windows": 2}
    with pytest.raises(ValueError):
        gi.live_check(good, past, 60)


def test_long_term_needs_180_days_and_a_range_above_zero():
    rng = np.random.default_rng(5)
    past, live = rng.normal(.02, .1, 120 * 20), rng.normal(.02, .1, 365 * 4)
    assert not gi.long_check(live[:360], past, 90)["long_term"]                    # good, but too early
    r = gi.long_check(live[:720], past, 180)
    assert r["long_term"] and r["low"] == pytest.approx(r["live"] - 1.96 * r["se"]) and r["low"] > 0
    assert (r["scheduled"], r["needed"], r["separate_days"]) == (720, 648, 180)
    assert gi.long_check(live, past, 365)["long_term"] and gi.long_check(live, past, 365)["needed"] == 1314
    few = live[:720].copy()
    few[240:312] = np.nan
    assert gi.long_check(few, past, 180)["long_term"]
    few[312] = np.nan
    assert not gi.long_check(few, past, 180)["long_term"]
    # The same numbers, each one repeated for two weeks: far fewer separate cases, so no proof.
    slow = np.concatenate([live[:240], np.repeat(rng.normal(.02, .1, 9), 56)[:480]])
    assert gi.long_check(slow, past, 180)["se"] > 3 * r["se"] and not gi.long_check(slow, past, 180)["long_term"]
    fading = np.concatenate([live[:240], live[240:720] - .015])                    # still above zero, but far below the history
    r = gi.long_check(fading, past + .02, 180)
    assert r["first_check"] and r["low"] > 0 and r["live"] < r["limit"] and not r["long_term"]
    for wrong in ((live[:120], 30), (live[:719], 180)):
        with pytest.raises(ValueError):
            gi.long_check(wrong[0], past, wrong[1])


def test_a_failed_first_check_stops_every_longer_report():
    rng = np.random.default_rng(5)
    past, live = rng.normal(.02, .1, 120 * 20), rng.normal(.02, .1, 365 * 4)
    refused = {"long_term": False, "why": "the first check failed"}
    bad, late = live.copy(), live.copy()
    bad[:240] -= .1                         # day 30 and day 60 fail, all later days are good
    late[:120] -= .05                       # day 30 fails, the extension to day 60 passes
    late[120:240] += .06
    assert not gi.live_check(bad[:120], past, 30)["pass"] and not gi.live_check(bad[:240], past, 60)["pass"]
    assert not gi.live_check(late[:120], past, 30)["pass"] and gi.live_check(late[:240], past, 60)["pass"]
    for days in (90, 180, 365):
        assert gi.long_check(bad[:days * 4], past, days) == refused
        assert gi.long_check(late[:days * 4], past, days)["first_check"] == 60
        assert gi.long_check(live[:days * 4], past, days)["first_check"] == 30
    missing = live.copy()
    missing[:60] = np.nan                   # too few forecasts for a first check at day 30 and at day 60
    assert gi.long_check(missing[:720], past, 180) == refused


def test_too_few_origins_cannot_pass_the_calibration():
    p, y = np.full((499, 3), 1 / 3), np.arange(499) % 3
    assert g.calibration(p, y) == [math.inf] * 3
    assert max(g.calibration(np.full((900, 3), 1 / 3), np.arange(900) % 3)) < .01


# ---------------------------------------------------------------- the whole program, on invented files

@pytest.fixture(scope="module")
def world(tmp_path_factory):
    """Invented prices and sources from 2018 to 18 Dec 2026, written as the downloader writes them."""
    d = tmp_path_factory.mktemp("g5")
    n = int((g5_test.END - g.DEV_START).total_seconds()) // 900
    rng = np.random.default_rng(8)
    level = np.repeat(np.sin(np.arange(n // 96 + 1) / 9), 96)[:n]              # calm and wild weeks follow each other
    p = 9000 * np.exp(np.cumsum(rng.normal(0, .002, n) * np.exp(.8 * level)))
    t = g.ms(g.DEV_START) + np.arange(n) * g.BAR
    cut = int((g.SEALED_START - g.DEV_START).total_seconds()) // 900
    (d / "sealed").mkdir()
    for part, a, b in (("", 0, cut), ("sealed", cut, n)):
        (d / part / "bitstamp.csv").write_text("".join(f"{x},{y:.2f},5\n" for x, y in zip(t[a:b], p[a:b])))
    days = (g5_test.END.date() - gi.FIRST_DAY).days
    split = (dt.date(2024, 1, 1) - gi.FIRST_DAY).days
    for i, f in enumerate([*gi.SOURCES, "btc_day"]):
        x = series(50 + i, days)
        if f == "btc_day":
            x[(g.DEV_START.date() - gi.FIRST_DAY).days:] = p[95::96] * 1.001
        for part, a, b in (("", 0, split), ("sealed", split, days)):
            (d / part / f"{f}.csv").write_text("".join(f"{gi.FIRST_DAY + dt.timedelta(days=j)},{x[j]:.6f}\n" for j in range(a, b)))
    (d / "sealed" / "sha256.json").write_text(json.dumps({f"{n}.csv": g5_test.sha(d / "sealed" / f"{n}.csv") for n in g5_test.names()}))
    return d


@pytest.fixture(scope="module")
def loaded(world):
    return g5_test.read(world, True)


def quantiles(h, use):
    q = np.full((len(h.origins), 9), np.nan)
    z = np.array([-1.2816, -.8416, -.5244, -.2533, 0, .2533, .5244, .8416, 1.2816])
    q[use] = (h.vol[1][h.origins][use] * math.sqrt(96))[:, None] * z
    return q


def test_the_program_chooses_in_development_and_judges_once(world, loaded, monkeypatch, tmp_path):
    monkeypatch.setattr(g5_test, "SETTINGS", tmp_path / "settings.json")
    monkeypatch.setattr(g5_test, "RESULT", tmp_path / "result.json")
    monkeypatch.setattr(g5_test, "GAINS", tmp_path / "gains.json")
    monkeypatch.setattr(g5_test, "frozen", lambda: json.loads((tmp_path / "settings.json").read_text()))
    monkeypatch.setattr(g5_test, "read", lambda folder, sealed, real=g5_test.read: loaded if sealed else real(folder, sealed))
    with pytest.raises(SystemExit):
        g5_test.main(["", str(world), "final"])                                # without the words that open the period
    assert g5_test.main(["", str(world), "development"]) == 0
    s = json.loads((tmp_path / "settings.json").read_text())
    assert s["reference"] == min(s["baseline_loss"], key=s["baseline_loss"].get) and set(s["l2"]) == {"M1", "M3"}
    assert s["l2"]["M1"] in g.L2_GRID and s["origins"] > 7000 and set(s["files"]) == {f"{n}.csv" for n in g5_test.names()}
    h = loaded[0]
    t = h.ends[h.origins]
    use = (t >= g.ms(g5_test.M2_START)) & ~np.isnan(h.band)
    whole = "".join(",".join(map(repr, [int(a), *map(float, b)])) + "\n" for a, b in zip(t[use], quantiles(h, use)[use]))
    run = world / "timesfm"
    final = lambda: g5_test.main(["", str(world), "final", "--open-sealed"])

    def finished(text, **other):
        (run / "quantiles.csv").write_text(text)
        (run / "record.json").write_text(json.dumps({**g5_test.timesfm_basis(world), "quantiles_sha256": g5_test.sha(run / "quantiles.csv"), **other}))
    run.mkdir()
    (run / "quantiles.csv").write_text(whole)
    with pytest.raises(SystemExit, match="no finished TimesFM run"):           # a file without a run
        final()
    finished(whole)
    (run / "quantiles.csv").write_text(whole.replace("0.0,", "0.1,", 1))
    with pytest.raises(SystemExit, match="recorded run"):                      # changed after the run
        final()
    for basis in g5_test.timesfm_basis(world):                                 # other weights, other freeze, other sealed set
        finished(whole, **{basis: "0" * 64})
        with pytest.raises(SystemExit, match="recorded run"):
            final()
    finished(whole[:whole.rindex("\n", 0, -2) + 1])
    with pytest.raises(SystemExit, match="every origin"):
        final()
    assert not (tmp_path / "result.json").exists()
    finished(whole)
    assert g5_test.main(["", str(world), "final", "--open-sealed"]) == 0
    r = json.loads((tmp_path / "result.json").read_text())["result"]
    assert r["M1"]["n"] == r["M3"]["n"] == 4 * 1082 + 1 and r["M2"]["n"] == 4 * 442 + 1
    assert all(len(r[m]["by_part"]) == 3 and r[m]["scored"] and not r[m]["pass_direction"] for m in r)
    past = np.array(json.loads((tmp_path / "gains.json").read_text())["M1"], float)
    assert len(past) == 4329 and np.nanmean(past) == pytest.approx(r["M1"]["gain"], abs=1e-8)
    assert gi.live_check(past[:120], past, 30)["windows"] == 36
    with pytest.raises(SystemExit, match="already done"):
        g5_test.main(["", str(world), "final", "--open-sealed"])


def test_development_files_must_be_the_frozen_ones(world):
    with pytest.raises(SystemExit, match="differ"):
        g5_test.same_files(world, {"files": {"bitstamp.csv": "0" * 64}})


def test_the_sealed_period_needs_a_committed_freeze(tmp_path, monkeypatch):
    monkeypatch.setattr(g5_test, "SETTINGS", tmp_path / "none.json")
    for step in ("timesfm", "final"):
        with pytest.raises(SystemExit, match="closed"):
            g5_test.main(["", str(tmp_path), step, "--open-sealed"])
    monkeypatch.setattr(g5_data, "get", lambda url: pytest.fail("a download started"))
    with pytest.raises(SystemExit, match="closed"):
        g5_data.main(["", str(tmp_path / "x"), "--open-sealed"])
    monkeypatch.setattr(g5_test, "SETTINGS", g5_test.ROOT / "README.md")        # exists, but the list is not committed or not equal
    monkeypatch.setattr(g5_test, "FROZEN", ["docs/no-such-file.json"])
    with pytest.raises(SystemExit, match="not committed"):
        g5_test.frozen()


@pytest.fixture
def frozen_folder(tmp_path, monkeypatch):
    """Development files that match the frozen settings, and a provider without internet."""
    calls = []
    for n in g5_test.names():
        (tmp_path / f"{n}.csv").write_text("2023-12-31,1\n")
    s = {"files": {f"{n}.csv": g5_test.sha(tmp_path / f"{n}.csv") for n in g5_test.names()}}
    monkeypatch.setattr(g5_test, "frozen", lambda: s)
    monkeypatch.setattr(g5_data, "bitstamp", lambda a, b: calls.append(a) or [(1, 2, 3)])
    monkeypatch.setattr(g5_data, "SOURCES", [lambda a, b, n=n: calls.append(a) or {n: [(a, len(calls)), (b, 5), ("2027-01-01", 9)]} for n in g5_test.names()[1:]])
    return tmp_path, calls


def test_a_file_that_ends_too_early_is_refused(frozen_folder, monkeypatch):
    d, _ = frozen_folder
    good = g5_data.SOURCES
    for day, ok in (("2026-05-23", False), ("2026-12-07", False), ("2026-12-08", True)):
        monkeypatch.setattr(g5_data, "SOURCES", [*good[:-1], lambda a, b, day=day: {g5_test.names()[-1]: [(a, 1), (day, 2), ("2026-12-18", "")]}])
        if ok:
            assert g5_data.main(["", str(d), "--open-sealed"]) == 0
        else:
            with pytest.raises(SystemExit, match="ends too early"):
                g5_data.main(["", str(d), "--open-sealed"])
            assert not (d / "sealed").exists()


def test_coin_metrics_asks_only_for_the_period_and_refuses_a_part(monkeypatch):
    asked, answer = [], {"data": [{"time": "2023-12-30T00:00:00.000000000Z", "PriceUSD": "1.5"}, {"time": "2023-12-31T00:00:00.000000000Z"}]}
    monkeypatch.setattr(g5_data, "get", lambda url: asked.append(url) or json.dumps(answer).encode())
    read = g5_data.coin_metrics("btc", {"btc_day": "PriceUSD"})
    assert read("2023-12-30", "2023-12-31") == {"btc_day": [("2023-12-30", "1.5"), ("2023-12-31", None)]}
    assert "start_time=2023-12-30&end_time=2023-12-31" in asked[0]
    answer["next_page_token"] = "x"
    with pytest.raises(SystemExit, match="more than one page"):
        read("2023-12-30", "2023-12-31")


def test_no_sealed_request_if_a_development_file_differs(frozen_folder):
    d, calls = frozen_folder
    (d / "gpr.csv").write_text("2023-12-31,2\n")
    with pytest.raises(SystemExit, match="differ"):
        g5_data.main(["", str(d), "--open-sealed"])
    assert calls == [] and not (d / "sealed").exists()


def test_the_sealed_files_are_downloaded_once_and_complete(frozen_folder, monkeypatch):
    d, calls = frozen_folder
    good = g5_data.SOURCES
    monkeypatch.setattr(g5_data, "SOURCES", [*good[:-1], lambda a, b: 1 / 0])
    with pytest.raises(ZeroDivisionError):
        g5_data.main(["", str(d), "--open-sealed"])
    assert not (d / "sealed").exists()                                         # half a set is no set
    with pytest.raises(SystemExit, match="not complete"):
        g5_test.sealed_files(d)
    monkeypatch.setattr(g5_data, "SOURCES", good)
    with pytest.raises(SystemExit, match="one set"):
        g5_data.main(["", str(d), "prices", "--open-sealed"])
    assert g5_data.main(["", str(d), "--open-sealed"]) == 0
    before, n = {p.name: p.read_bytes() for p in (d / "sealed").iterdir()}, len(calls)
    assert set(before) == {"sha256.json", *(f"{x}.csv" for x in g5_test.names())} and b"2027" not in before["gpr.csv"]
    with pytest.raises(SystemExit, match="exist already"):
        g5_data.main(["", str(d), "--open-sealed"])
    assert len(calls) == n and before == {p.name: p.read_bytes() for p in (d / "sealed").iterdir()}
    (d / "sealed" / "y2.csv").write_text("changed")
    with pytest.raises(SystemExit, match="have changed"):
        g5_test.sealed_files(d)


def test_a_result_is_never_replaced(tmp_path):
    g5_test.write_once(tmp_path / "r", "one")
    with pytest.raises(FileExistsError):
        g5_test.write_once(tmp_path / "r", "two")
    assert (tmp_path / "r").read_text() == "one"


def test_m2_and_m3_use_no_future(world, loaded):
    """Prices and sources after a moment change; every forecast up to that moment stays the same."""
    h, _, inputs, _ = loaded
    cut = int((dt.datetime(2025, 11, 5, 6, tzinfo=UTC) - g.DEV_START).total_seconds()) // 900 - 1
    c = h.close.copy()
    c[cut + 1:] *= np.exp(np.cumsum(np.random.default_rng(2).normal(0, .004, len(c) - cut - 1)))
    h2 = g.History(c, g.DEV_START)
    last = dt.date(2026, 12, 18)
    files = {k: gi.read_daily([world / f"{k}.csv", world / "sealed" / f"{k}.csv"], last) for k in gi.SOURCES}
    known = (dt.date(2025, 11, 5) - gi.FIRST_DAY).days                         # nothing of this day is out at 06:00
    for x in files.values():
        x[known:] *= 2 + np.sin(np.arange(len(x) - known))
    other, _ = gi.source_inputs(files, h2.ends[h2.origins])
    before = h.origins <= cut
    assert np.array_equal(inputs[before], other[before]) and not np.array_equal(inputs[~before], other[~before])
    a, b = gi.m3(h, inputs, 10.0), gi.m3(h2, other, 10.0)
    assert np.array_equal(a[before], b[before], equal_nan=True) and not np.array_equal(a[~before], b[~before], equal_nan=True)
    q = quantiles(h, ~np.isnan(h.band))
    pa, pb = gi.m2(g.m1(h, 10.0), gi.timesfm_chances(h, q)), gi.m2(g.m1(h2, 10.0), gi.timesfm_chances(h2, q))
    assert np.array_equal(pa[before], pb[before], equal_nan=True)
    i = h.origins[before][-1]
    assert np.array_equal(gi.context(h.close, i), gi.context(h2.close, i))


def test_m2_is_half_and_half_with_the_live_conversion(loaded):
    h = loaded[0]
    q, p = quantiles(h, ~np.isnan(h.band)), g.m1(h, 10.0)
    j = 6000
    t = class_probs(list(q[j]), h.band[j])
    assert gi.m2(p, gi.timesfm_chances(h, q))[j] == pytest.approx([(a + b) / 2 for a, b in zip(p[j], t)])


def test_timesfm_runs_one_origin_at_a_time_and_checks_the_weights(world, loaded, monkeypatch, tmp_path):
    import sys
    import types
    h = loaded[0]
    weights = tmp_path / "model.safetensors"
    weights.write_bytes(b"other")
    monkeypatch.setitem(sys.modules, "huggingface_hub", types.SimpleNamespace(hf_hub_download=lambda *a, **k: str(weights)))
    folder = tmp_path / "f"
    (folder / "sealed").mkdir(parents=True)
    (folder / "sealed" / "sha256.json").write_text("{}")
    monkeypatch.setattr(g5_test, "SETTINGS", folder / "sealed" / "sha256.json")
    with pytest.raises(SystemExit, match="weight file"):
        g5_test.timesfm(folder)
    assert not (folder / "timesfm").exists()
    from models.worker import worker

    class Fake:
        load_errors, versions, calls = {}, {"v": 1}, []

        def _timesfm_quantiles(self, assets, logs):
            assert len(assets) == 1 and logs["BTC"] == math.log(assets[0]["candles"][-1]["close"])
            self.calls.append(len(assets[0]["candles"]))
            return {("BTC", "24h"): [x / 100 for x in range(9)]}
    monkeypatch.setattr(worker, "ModelRuntime", Fake)
    monkeypatch.setattr(g5_test, "WEIGHTS", g5_test.sha(weights))
    monkeypatch.setattr(g5_test, "read", lambda *a: loaded)
    out = g5_test.timesfm(folder)
    first = (folder / "timesfm" / "quantiles.csv").read_text().splitlines()[0].split(",")
    assert out["origins"] == len(Fake.calls) == int((h.ends[h.origins] >= g.ms(g5_test.M2_START)).sum()) and set(Fake.calls) == {1024}
    assert int(first[0]) == g.ms(g5_test.M2_START) and len(first) == 10
    path, record = g5_test.timesfm_run(folder)
    assert record["weights_sha256"] == g5_test.sha(weights) and record["versions"] == {"v": 1} and path.name == "quantiles.csv"
    with pytest.raises(SystemExit, match="exists already"):
        g5_test.timesfm(folder)


def test_the_control_price_stops_the_test_and_changes_nothing():
    close = np.exp(np.random.default_rng(1).normal(0, .001, 200 * 96)) * 100
    day = np.full((g.DEV_START.date() - gi.FIRST_DAY).days + 200, np.nan)
    day[-200:] = close[95::96]
    day[-1] *= 1.05
    assert g5_test.control(close, day)["share_over_2_percent"] == pytest.approx(1 / 200)
    for change in (slice(-5, None), slice(-1, None)):
        other = day.copy()
        other[change] *= 1.15 if change.start == -1 else 1.03
        with pytest.raises(SystemExit, match="control price"):
            g5_test.control(close, other)
