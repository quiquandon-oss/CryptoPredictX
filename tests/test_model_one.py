"""Model 1 live. Made-up prices only."""
import datetime as dt
import json
import math
import random
from pathlib import Path

import numpy as np
import pytest
import yaml

from models import g5_history as g
from models import model_one as mo
from models.challengers import INTERVAL_MS, append, iso, read_jsonl

ROOT = Path(__file__).resolve().parents[1]
ORIGIN = g.ms(dt.datetime(2026, 12, 25, 6, tzinfo=dt.timezone.utc))
SETTINGS = json.loads(mo.SETTINGS.read_text())


def prices(end=ORIGIN, days=31, seed=1):
    rng, p, out = random.Random(seed), 11.0, {}
    for i in range(days * 96, -1, -1):
        p += rng.gauss(0, 0.002)
        out[end - i * INTERVAL_MS] = math.exp(p)
    return out


def base(origin=ORIGIN):
    return {"origin_ms": origin, "horizon": "24h", "model": "B1-class-prior", "probs": [0.3, 0.3, 0.4], "k": 0.4, "sigma": 0.002, "band": 0.012,
            "n_train": 175, "n_bars": 96, "target_utc": iso(origin + mo.DAY_MS)}


def ledger(root, bars, origin=ORIGIN):
    folder = root / "candles" / mo.SOURCE / "BTC" / "15m"
    folder.mkdir(parents=True)
    (folder / "x.csv").write_text("open_time_ms,close\n" + "".join(f"{t - INTERVAL_MS},{c!r}\n" for t, c in sorted(bars.items())))
    append(root / "forecasts" / "BTC" / "2026-12.jsonl", [base(origin)])
    return root


def run(root, origin=ORIGIN, late=12 * 60_000):
    assert mo.main(["x", str(root)], clock=lambda: origin + late) == 0
    return [f for f in read_jsonl(root / "forecasts" / "BTC") if f["model"] in (mo.MODEL, mo.REFERENCE)]


@pytest.mark.parametrize("hour", [0, 6, 12, 18])
@pytest.mark.parametrize("day", [25, 26, 27, 28])                      # Friday to Monday
def test_the_inputs_and_chances_are_those_of_the_history_test(day, hour):
    origin = g.ms(dt.datetime(2026, 12, day, hour, tzinfo=dt.timezone.utc))
    bars = prices(origin, days=32, seed=day * 100 + hour)
    for gap in (400, 401, 1500):                                         # missing bars in the 7 and 30 days, not in the last day
        del bars[origin - gap * INTERVAL_MS]
    first = min(bars) - INTERVAL_MS
    close = np.array([bars.get(first + (i + 1) * INTERVAL_MS, np.nan) for i in range(32 * 96 + 1)])
    h = g.History(close, dt.datetime.fromtimestamp(first / 1000, dt.timezone.utc))
    j = int(np.flatnonzero(h.ends[h.origins] == origin)[0])
    h.k[:] = 0.4
    x = h.features("M1")[j]
    assert mo.inputs(bars, origin, 0.4) == pytest.approx(x.tolist(), abs=1e-9)
    fit = SETTINGS["fits"]["2026"]
    f = mo.forecast(SETTINGS, bars, base(origin))

    def by_numpy(part, x):
        m = g.Logistic(1.0, len(part["w"][0]))
        m.mean, m.sd, m.w = (np.array(part[n]) for n in ("mean", "sd", "w"))
        return m.predict(x[None])[0]

    q = by_numpy(fit["B3"], x[:1])[1]
    assert f["probs"] == pytest.approx((0.01 + 0.97 * by_numpy(fit["M1"], x)).tolist(), abs=1e-7)
    assert f["reference"] == pytest.approx([0.01 + 0.97 * v for v in ((1 - q) / 2, (1 - q) / 2, q)], abs=1e-7)
    assert sum(f["probs"]) == pytest.approx(1, abs=1e-6) and f["quantiles"] == sorted(f["quantiles"])


def test_both_records_are_written_once_and_a_later_price_changes_nothing(tmp_path):
    bars = prices()
    rows = run(ledger(tmp_path / "a", bars))
    assert [r["model"] for r in rows] == [mo.MODEL, mo.REFERENCE] == ["M1-move-size", "B3-volatility"]
    assert all(r["model_version"] == "m1-g5v5.3-2026" and r["band"] == 0.012 and r["experimental"] is True for r in rows)
    assert run(tmp_path / "a") == rows
    later = {**bars, **{ORIGIN + i * INTERVAL_MS: 1.0 for i in range(1, 97)}}
    assert [r["probs"] for r in run(ledger(tmp_path / "b", later))] == [r["probs"] for r in rows]


@pytest.mark.parametrize("hours, late", [(1, 12 * 60_000), (5, 12 * 60_000), (0, 46 * 60_000), (0, -60_000)])
def test_only_every_six_hours_and_never_late_or_early(tmp_path, hours, late):
    origin = ORIGIN + hours * mo.HOUR_MS
    assert run(ledger(tmp_path, prices(origin), origin), origin, late) == []


@pytest.mark.parametrize("gone", [range(3, 4), range(200, 220), range(2000, 2100), range(96, 97)])
def test_missing_prices_give_one_event_and_no_guess(tmp_path, gone):
    bars = prices()
    for i in gone:
        del bars[ORIGIN - i * INTERVAL_MS]
    root = ledger(tmp_path, bars)
    assert run(root) == [] == run(root)
    events = read_jsonl(root / "events")
    assert len(events) == 1 and events[0]["type"] == "no_prediction" and events[0]["models"] == [mo.MODEL, mo.REFERENCE]


def test_a_price_that_stands_still_gives_no_forecast():
    with pytest.raises(ValueError):
        mo.inputs({t: 100.0 for t in prices()}, ORIGIN, 0.4)


def test_the_fit_of_the_year_is_used_and_its_name_is_stored():
    s = {"version": "v", "fits": {"2026": {"a": 1}, "2027": {"a": 2}}}
    at = lambda *d: g.ms(dt.datetime(*d, tzinfo=dt.timezone.utc))
    assert mo.fit_of(s, at(2026, 12, 31, 18)) == ("v-2026", {"a": 1})
    assert mo.fit_of(s, at(2027, 1, 1)) == ("v-2027", {"a": 2})
    assert mo.fit_of({**s, "fits": {"2026": {"a": 1}}}, at(2027, 1, 1)) == ("v-2026", {"a": 1})
    with pytest.raises(ValueError):
        mo.fit_of(s, at(2025, 1, 1))


def test_the_recipe_of_the_yearly_fit_is_the_one_of_the_test():
    from research.fit_model_one import fit
    n, rng = 500 * 96, np.random.default_rng(3)
    close = np.exp(np.cumsum(rng.normal(0, .002, n) * (1 + .5 * np.sin(np.arange(n) / 300))) + 11)
    h = g.History(close, dt.datetime(2025, 9, 1, tzinfo=dt.timezone.utc))
    x, l2 = h.features("M1"), 100.0
    made = fit(h, 2026, l2)
    if made["M1"]["rows"] < 300:
        made = fit(h, 2027, l2)
        year = 2027
    else:
        year = 2026
    want = g._smooth(g.walk_forward(h, x, h.label, 3, l2, first_year=year))
    t = h.ends[h.origins]
    j = np.flatnonzero((t >= g.ms(dt.datetime(year, 1, 1, tzinfo=dt.timezone.utc))) & ~np.isnan(want).any(1))[5]
    got = [0.01 + 0.97 * p for p in mo.logistic({k: made["M1"][k] for k in ("mean", "sd", "w")}, x[j].tolist())]
    assert got == pytest.approx(want[j].tolist(), abs=1e-9)


def test_the_hourly_job_runs_it_after_the_simple_forecasts_and_a_fault_stops_nothing():
    steps = yaml.safe_load((ROOT / ".github/workflows/collect.yml").read_text())["jobs"]
    steps = next(j["steps"] for j in steps.values() if any("cpx-forecast ledger" in s.get("run", "") for s in j["steps"]))
    at = lambda text: next(i for i, s in enumerate(steps) if text in s.get("run", ""))
    step = steps[at("models.model_one ledger")]
    assert step["run"].splitlines() == ["failed=0", "python -m models.price_stats ledger BTC || failed=1", "python -m models.model_one ledger || failed=1", "python -m models.fed_range ledger || failed=1", 'exit "$failed"']
    assert at("cpx-forecast ledger BTC") < at("models.model_one ledger") < at("cpx-report ledger BTC")
    assert step["continue-on-error"] is True and step["timeout-minutes"] == 1 and "env" not in step
