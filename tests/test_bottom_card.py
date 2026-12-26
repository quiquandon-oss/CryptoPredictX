"""The bottom signs: the rule, one calculation a day, and a page that never shows an old or broken answer. All values are invented."""
import datetime as dt
import json
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "tests")]

from models import bottom_card as bc  # noqa: E402
from test_site_contract import node  # noqa: E402

LAST = dt.date(2026, 12, 23)
N = 1900
DAYS = [(LAST - dt.timedelta(days=N - 1 - i)).isoformat() for i in range(N)]


def data(price, mvrv=2.0, income=lambda i: 100.0, power=lambda i: 100.0 + i, fear=60.0, usdt=lambda i: 100.0):
    btc = {d: {"PriceUSD": price(i), "CapMVRVCur": mvrv, "IssTotUSD": income(i), "HashRate": power(i)} for i, d in enumerate(DAYS)}
    return {"btc": btc, "usdt": {d: {"CapMrktCurUSD": usdt(i)} for i, d in enumerate(DAYS)}, "fear": {d: fear for d in DAYS}}


def rise(i):
    return 100 + i


def crash(i):  # a long rise, then 420 days of fall
    return 100 + i if i < N - 420 else (100 + N - 420) * .994 ** (i - N + 420)


def bad():
    return data(crash, .8, lambda i: 100 if i < N - 1 else 40, lambda i: 100 if i < N - 40 else 90, 10)


def test_a_rise_has_no_sign_and_a_deep_fall_has_all():
    up = bc.card(data(rise), LAST)
    assert up["points"] == 0 and not any(on for _, on in up["signs"].values()) and up["cases"] == [] and up["day"] == "2026-12-23"
    down = bc.card(bad(), LAST)
    assert down["points"] == 10 and all(on for _, on in down["signs"].values()) and list(down["signs"]) == list(bc.SIGNS)
    assert down["signs"]["owners"][0] == .8 and down["signs"]["fear"][0] == 10 and down["signs"]["months"][0] == pytest.approx(421 / (365 / 12), abs=.05)
    assert [c["year_pct"] for c in down["cases"]] == [None] and down["cases"][0]["last"] == "2026-12-23" and down["cases"][0]["most"] == 10


@pytest.mark.parametrize("name,value,on", [("top", -50, 1), ("top", -49.9, 0), ("long", 0, 0), ("long", -.1, 1), ("half", -30, 0), ("half", -30.1, 1),
                                           ("rsi", 35, 1), ("rsi", 35.1, 0), ("owners", 1, 0), ("owners", .99, 1), ("usdt", 95, 0), ("usdt", 95.1, 1),
                                           ("income", 50, 0), ("income", 49.9, 1), ("power", 0, 0), ("power", -.1, 1), ("fear", 25, 1), ("fear", 25.1, 0),
                                           ("months", 12, 1), ("months", 11.9, 0), ("top", None, 0)])
def test_each_limit(name, value, on):
    assert bc.is_on(name, value) == bool(on)


def test_a_day_never_uses_a_later_day():
    d, day = bad(), dt.date.fromisoformat(DAYS[-200])
    old = bc.card(d, day)
    for later in DAYS[-199:]:
        d["btc"][later]["PriceUSD"] = 9e9
    assert bc.card(d, day) == old


def test_a_missing_value_gives_no_answer_and_names_only_the_sign():
    d = data(rise)
    del d["btc"][DAYS[-1]]["CapMVRVCur"]
    with pytest.raises(ValueError, match="^no value from owners$"):
        bc.card(d, LAST)
    for day in (DAYS[-1], DAYS[900]):
        d = data(rise)
        del d["btc"][day]
        with pytest.raises(ValueError, match="^no value from Coin Metrics"):
            bc.card(d, LAST)


def test_cases_join_near_days_and_count_the_year():
    h = bc.History(data(rise), LAST)
    points = {i: 0 for i in range(bc.LONG, N)} | {1400: 7, 1455: 9, 1520: 7, 1880: 8}
    assert [(c["first"], c["last"], c["most"], c["year_pct"]) for c in h.cases(points)] == [
        (DAYS[1400], DAYS[1455], 9, round(100 * 365 / 1500, 1)), (DAYS[1520], DAYS[1520], 7, round(100 * 365 / 1620, 1)), (DAYS[1880], DAYS[1880], 8, None)]


def published(tmp_path, part):
    (tmp_path / "summary.json").write_text(json.dumps({"page": {"bottom": part}}))
    for c in (["init", "-q"], ["add", "."], ["-c", "user.name=t", "-c", "user.email=t@t", "-c", "commit.gpgsign=false", "commit", "-qm", "x"]):
        subprocess.run(["git", "-C", str(tmp_path), *c], check=True)


def test_one_calculation_a_day_and_a_fault_keeps_the_last_answer(tmp_path, capsys):
    old, asked = {"day": "2026-12-22"}, []
    published(tmp_path, old)

    def at(hour, calculate):
        return bc.current(tmp_path, dt.datetime(2026, 12, 24, hour, tzinfo=dt.timezone.utc), calculate)

    def new(last):
        asked.append(last)
        return {"day": last.isoformat()}

    def fault(last):
        raise RuntimeError("secret 123")

    assert at(3, new) == old and asked == [] and at(4, new) == {"day": "2026-12-23"} and asked == [LAST]
    assert at(4, fault) == old and "123" not in capsys.readouterr().out
    published(tmp_path, {"day": "2026-12-23"})
    assert at(9, fault) == {"day": "2026-12-23"}


def test_the_page_shows_the_signs_and_drops_a_broken_or_old_answer():
    good = bc.card(bad(), LAST)
    some = {**good, "points": 5, "signs": {k: [v[0], i < 5] for i, (k, v) in enumerate(good["signs"].items())},
            "cases": [{"first": "2022-06-13", "last": "2023-01-01", "most": 9, "fell_pct": -29.6, "year_pct": 15.8},
                      {"first": "2026-12-03", "last": "2026-12-20", "most": 9, "fell_pct": -19.2, "year_pct": None}]}
    none = {**bc.card(data(rise), LAST)}
    node(f"const full={json.dumps(good)},some={json.dumps(some)},none={json.dumps(none)};" + r"""
const page=(x,t=now)=>{const d=make();d.page.bottom=x;return show("analysis/bottom",d,{},t);};
let h=page(full);has(h,"Strong sign","10/10","10 of 10 signs are on","Strong</b> since","0.80× what owners paid","running","no advice to buy","Coin Metrics");not(h,"NaN","undefined","null",">Off<");
h=page(some);has(h,"Maybe","5/10","from 3 December to 20 December","up to 9 signs","Jun 2022","−30%","+16%","Only 1 finished case since 2014","not proof");not(h,"NaN","undefined","Strong sign");
h=page(none);has(h,"No sign","0/10");not(h,"What happened after","NaN","undefined");
for(const f of[x=>{x.day="2026-12-19";},x=>{x.day="2026-12-26";},x=>{x.day="bad";},x=>{delete x.signs.rsi;},x=>{x.signs.top[0]=null;},x=>{x.points=9;},x=>{x.cases=null;},x=>{x.cases[0].fell_pct="1";}]){const x=structuredClone(full);f(x);has(page(x),"No bottom signs now");}
has(page(null),"No bottom signs now");has(page(undefined),"No bottom signs now");
""")
