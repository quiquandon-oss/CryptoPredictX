"""Bitcoin options: right numbers, a second provider, and one row an hour that the raw sources can use."""
import datetime as dt
import io
import json
import urllib.error
from pathlib import Path

import pytest
import yaml

from models import options as o
from models import source_weights as sw
from models.raw_sources import HOUR, Signal

NOW = o.expiry(26, 12, 24) + 10 * 60_000                   # 24 Dec 2026, 08:10 UTC
MON = "JAN FEB MAR APR MAY JUN JUL AUG SEP OCT NOV DEC".split()


def chain(vol=lambda days, strike: 50.0, days=(0, 2, 9, 23, 37, 92), forward=50_250.0):
    out = []
    for d in days:
        e = dt.datetime.fromtimestamp((o.expiry(26, 12, 24) + d * o.DAY_MS) / 1000, dt.timezone.utc)
        for k in range(30_000, 71_000, 1000):
            for side in "CP":
                out.append({"instrument_name": f"BTC-{e.day}{MON[e.month - 1]}{e:%y}-{k}-{side}", "mark_iv": vol(d, k),
                            "underlying_price": forward, "open_interest": 2.0 if side == "C" else 1.0})
    return {"result": out}


def as_okx(body):
    rows = []
    for r in body["result"]:
        _, day, k, side = r["instrument_name"].split("-")
        e = dt.datetime.strptime(day.title(), "%d%b%y")
        rows.append({"instId": f"BTC-USD_UM-{e:%y%m%d}-{k}-{side}", "markVol": str(r["mark_iv"] / 100), "fwdPx": str(r["underlying_price"])})
    return {"data": rows}


def test_flat_volatility_and_open_interest():
    quotes, puts, calls = o.deribit(chain())
    assert o.expected_volatility(quotes, NOW) == pytest.approx(50.0)
    assert calls == 2 * puts == 2 * 6 * 41


def test_price_between_strikes_and_time_between_expiries():
    # 1 point a strike step: a quarter of the way from 50,000 to 51,000
    quotes, *_ = o.deribit(chain(lambda d, k: 50 + (k - 50_000) / 1000))
    assert o.expected_volatility(quotes, NOW) == pytest.approx(50.25)
    # 40% until day 23, 60% until day 37: total variance is linear in time
    quotes, *_ = o.deribit(chain(lambda d, k: 40.0 if d <= 23 else 60.0))
    t0, t1 = 23 - 10 / 1440, 37 - 10 / 1440
    w = 1600 * t0 + (3600 * t1 - 1600 * t0) * (30 - t0) / (t1 - t0)
    assert o.expected_volatility(quotes, NOW) == pytest.approx((w / 30) ** .5)


def test_an_option_that_ends_today_has_no_effect():
    quotes, *_ = o.deribit(chain(lambda d, k: 300.0 if d == 0 else 50.0))
    assert o.expected_volatility(quotes, NOW) == pytest.approx(50.0)


@pytest.mark.parametrize("body", [{}, {"result": []}, {"result": chain()["result"][:20]}, {"error": {"code": 1}}])
def test_an_incomplete_list_is_refused(body):
    with pytest.raises(o.Failed):
        o.deribit(body)


def test_no_expiry_after_30_days_or_a_wrong_number_is_refused():
    for body in (chain(days=(2, 9, 23)), chain(lambda d, k: 900.0)):
        with pytest.raises(o.Failed):
            o.expected_volatility(o.deribit(body)[0], NOW)


def test_okx_gives_the_same_number():
    body = chain(lambda d, k: 45 + (k - 50_000) / 2000 + d / 10)
    assert o.expected_volatility(o.okx(as_okx(body)), NOW) == pytest.approx(o.expected_volatility(o.deribit(body)[0], NOW))


def getter(deribit=None, okx=None):
    def get(url):
        x = deribit if "deribit" in url else okx
        if x is None:
            raise o.Failed("HTTP 403")
        return x
    return get


def test_second_provider_and_a_full_failure():
    r = o.collect(NOW, getter(okx=as_okx(chain())))
    assert r["provider"] == "OKX" and r["value"] == 50 and "opt_oi_puts_btc" not in r and r["errors"] == {"Deribit": "HTTP 403"}
    r = o.collect(NOW, getter())
    assert "value" not in r and set(r["errors"]) == {"Deribit", "OKX"}


def test_one_complete_row_an_hour_and_a_new_try_after_a_failure(tmp_path):
    good = getter(chain())
    assert o.run(tmp_path, NOW, getter()) and o.run(tmp_path, NOW + 1, good)
    assert o.run(tmp_path, NOW + 2, good) is None
    assert o.run(tmp_path, NOW + HOUR, good)
    assert len(o.stored(tmp_path)) == 3


def test_fetch_tries_again_only_when_it_can_help():
    calls = []

    def opener(code):
        def go(req, timeout):
            calls.append(code)
            raise urllib.error.HTTPError(req.full_url, code, "secret text", {}, io.BytesIO())
        return go
    for code, n in ((403, 1), (503, 3)):
        calls.clear()
        with pytest.raises(o.Failed, match=f"^HTTP {code}$"):
            o.fetch(o.DERIBIT, opener(code), lambda s: None)
        assert len(calls) == n


class Old:
    """The V1 API: its last Deribit values are of 4 December."""
    t = NOW - 20 * o.DAY_MS

    def history(self, source, start, end):
        v = {"deribit_dvol": {"value": 44.0}, "deribit_options": {"opt_oi_puts_btc": 1, "opt_oi_calls_btc": 2}}.get(source, {"price": 1.0})
        return [{"t": self.t, "observed_at": self.t, "values": v}]

    def latest(self):
        return [{"id": i, "provider": "Deribit" if "deribit" in i else "x", "group": "g", "status": "stale" if "deribit" in i else "ok",
                 "reason": "Provider data is too old", "observed_at": self.t} for i in ("deribit_dvol", "deribit_options", "oil")]


def test_the_sources_continue_from_the_ledger(tmp_path):
    for h in range(26):
        o.run(tmp_path, NOW - (25 - h) * HOUR, getter(chain(lambda d, k: 50.0 + h, days=(-1, 2, 9, 22, 37))))
    api = o.WithOptions(Old(), tmp_path, lambda: NOW)
    rows = api.history("deribit_dvol", 0, NOW)
    assert len(rows) == 27 and rows[0]["values"] == {"value": 44.0}
    assert len(api.history("oil", 0, NOW)) == 1
    assert len(api.history("deribit_dvol", 0, NOW - HOUR)) == 26             # nothing after the end of the window
    assert Signal("deribit_dvol", rows).at(NOW) == pytest.approx(__import__("math").log(75 / 51))
    # The first new day is never compared with the old index of 4 December.
    assert Signal("deribit_dvol", rows).at(NOW - 20 * HOUR) is None
    assert Signal("deribit_options", api.history("deribit_options", 0, NOW)).at(NOW) == pytest.approx(0.5)
    assert [s["status"] for s in api.latest()] == ["ok", "ok", "ok"]
    late = o.WithOptions(Old(), tmp_path, lambda: NOW + 4 * HOUR).latest()
    assert [s["status"] for s in late] == ["stale", "ok", "ok"]


def test_without_ledger_rows_nothing_changes(tmp_path):
    assert o.WithOptions(Old(), tmp_path, lambda: NOW).latest() == Old().latest()


def test_the_status_for_the_monitor_shows_the_provider(tmp_path):
    o.run(tmp_path, NOW, getter(okx=as_okx(chain())))
    (tmp_path / "summary.json").write_text("{}")
    sw.record_status(tmp_path, o.WithOptions(Old(), tmp_path, lambda: NOW), None, NOW)
    rows = json.loads((tmp_path / "summary.json").read_text())["sources"]["rows"]
    assert [(r["provider"], r["status"]) for r in rows[:2]] == [("OKX", "ok"), ("Deribit", "stale")]
    assert "50" not in json.dumps([r["reason"] for r in rows])


def test_the_hourly_run_reads_the_options_before_the_weights():
    jobs = yaml.safe_load((Path(__file__).parent.parent / ".github/workflows/collect.yml").read_text())["jobs"]
    steps = jobs["collect"]["steps"]
    runs = [s.get("run", "") for s in steps]
    i = next(n for n, r in enumerate(runs) if "models.options run" in r)
    assert i < next(n for n, r in enumerate(runs) if "models.source_weights run" in r)
    assert steps[i]["continue-on-error"] is True and "env" not in steps[i]


class Raw:
    def __init__(self, rows=()):
        self.rows = list(rows)

    def history(self, source, start, end):
        return [r for r in self.rows if start <= r["t"] <= end]

    def latest(self):
        return [{"id": "deribit_dvol", "provider": "Deribit", "status": "stale", "observed_at": 0}]


def hourly(tmp_path, providers, first=NOW - 60 * HOUR):
    """One stored row an hour; a Deribit value is 50 and an OKX value is 80."""
    folder = tmp_path / "context" / "options"
    folder.mkdir(parents=True)
    rows = [{"t": first + i * HOUR, "errors": {}, "provider": p, "value": 50.0 if p == "Deribit" else 80.0} for i, p in enumerate(providers)]
    (folder / "2026-12.jsonl").write_text("".join(json.dumps(r) + "\n" for r in rows))
    return rows


@pytest.mark.parametrize("providers", [["Deribit"] * 40 + ["OKX"] * 20, ["OKX"] * 20 + ["Deribit"] * 40, ["Deribit", "OKX"] * 30])
def test_a_provider_switch_makes_no_change_in_the_signal(tmp_path, providers):
    rows = hourly(tmp_path, providers)
    api = o.WithOptions(Raw(), tmp_path, lambda: NOW)
    got = Signal("deribit_dvol", api.history("deribit_dvol", 0, NOW))
    assert set(got.x) == {got.x[0]} and len(got.x) == providers.count("Deribit")
    changes = [got.at(r["t"]) for r in rows]
    assert {c for c in changes if c is not None} == {0} and got.at(rows[-1]["t"]) == (None if providers[-5:] == ["OKX"] * 5 else 0)


def test_the_status_still_shows_okx_when_it_is_the_newest(tmp_path):
    hourly(tmp_path, ["Deribit", "OKX"], first=NOW - HOUR)
    s = o.WithOptions(Raw(), tmp_path, lambda: NOW).latest()[0]
    assert (s["provider"], s["status"]) == ("OKX", "ok")


def test_old_rows_and_our_rows_never_overlap(tmp_path):
    rows = hourly(tmp_path, ["OKX"] + ["Deribit"] * 5)
    old = [{"t": r["t"] + d, "observed_at": r["t"] + d, "values": {"value": 90.0}} for r in rows for d in (-9 * HOUR, 60_000)]
    got = o.WithOptions(Raw(old), tmp_path, lambda: NOW).history("deribit_dvol", 0, NOW)
    first = rows[1]["t"]
    assert all((r["values"]["value"] == 50.0) == (r["t"] >= first) for r in got) and len(got) > 6
    late = o.WithOptions(Raw(old), tmp_path, lambda: NOW).history("deribit_dvol", rows[3]["t"], NOW)
    assert {r["values"]["value"] for r in late} == {50.0}
