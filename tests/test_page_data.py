"""Data for the new app pages: calculated only from the ledger and one public price call."""
import datetime as dt
import json
import math
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest
import yaml

from models import page_data as pd
from models.etf_features import days_digest
from models.challengers import HOUR_MS, INTERVAL_MS, iso

NOW = dt.datetime(2026, 12, 24, 15, 11, tzinfo=dt.timezone.utc)
LAST = int(NOW.timestamp() * 1000) // HOUR_MS * HOUR_MS
UP, DOWN, FLAT = [0.6, 0.3, 0.1], [0.2, 0.5, 0.3], [0.1, 0.2, 0.7]
REST = {"asset": "BTC", "sources": {"rows": [1]}, "news": {"rows": [2]}}
Q = [x / 100 for x in range(-4, 5)]
COINS = [{"universe": [{"name": n} for n in ("BTC", "ETH", "LINK", "HYPE")]},
         [{"markPx": "110", "prevDayPx": "100"}, {"markPx": "110", "prevDayPx": "100"},
          {"markPx": "9", "prevDayPx": "10"}, {"markPx": "1", "prevDayPx": None}]]


@pytest.fixture(autouse=True)
def no_trend_download(monkeypatch):
    monkeypatch.setattr(pd.trend_card, "current", lambda root, now: None)
    monkeypatch.setattr(pd.bottom_card, "current", lambda root, now: None)


def ledger(tmp_path, skip=()):
    """50 hours. Chronos says UP, TimesFM DOWN, the simple models FLAT, DOWN, FLAT. The price always ends UP by 2%."""
    probs = dict(zip((*pd.AI.values(), *pd.SIMPLE), (UP, DOWN, FLAT, DOWN, FLAT)))
    forecasts, outcomes = [], []
    for i in range(50):
        o = LAST - i * HOUR_MS
        for m, p in probs.items():
            if (i, m) in skip:
                continue
            f = {"origin_ms": o, "horizon": "24h", "model": m, "probs": p}
            forecasts.append({**f, "quantiles": Q} if m in pd.AI.values() else f)
            if i >= 24:
                outcomes.append({"origin_ms": o, "horizon": "24h", "model": m, "status": "RESOLVED", "label": "UP", "log_return": 0.02})
    for name, rows in (("forecasts", forecasts), ("outcomes", outcomes)):
        (tmp_path / name / "BTC").mkdir(parents=True)
        (tmp_path / name / "BTC/2026-12.jsonl").write_text("".join(json.dumps(r) + "\n" for r in rows))
    d = tmp_path / "candles/hyperliquid-perp/BTC/15m"
    d.mkdir(parents=True)
    d.joinpath("2026-12.csv").write_text("open_time_ms,close\n" + "".join(
        f"{LAST - (i + 1) * INTERVAL_MS},{50000 - i}\n" for i in range(200)))
    (tmp_path / "summary.json").write_text(json.dumps(REST))
    return tmp_path


def test_the_part_is_added_and_the_rest_of_the_ledger_stays(tmp_path):
    root = ledger(tmp_path)
    before = {p: p.read_bytes() for p in root.rglob("*.*l*") if p.is_file() and p.name != "summary.json"}
    page = pd.run(root, NOW, lambda: COINS)
    assert json.loads((root / "summary.json").read_text()) == {**REST, "page": page}
    assert before and all(p.read_bytes() == b for p, b in before.items())


def test_forecasts_give_the_most_likely_class_and_the_range_in_dollars(tmp_path):
    f = pd.build(ledger(tmp_path), NOW, lambda: COINS)["forecasts"]
    a, b = f["latest"]["models"]["chronos"]["24h"], f["latest"]["models"]["timesfm"]["24h"]
    assert (f["latest"]["origin_utc"], f["latest"]["price"]) == (iso(LAST), 50000) and (a["call"], b["call"]) == ("UP", "DOWN")
    assert a["move_pct"] == 0 and a["prices"][0] == round(50000 * math.exp(-0.04), 1) and len(a["prices"]) == 9
    # Yesterday is the last start of Model 1 (00, 06, 12, 18 UTC) that is 24 hours old: here 12:00, 3 hours earlier.
    assert f["yesterday"]["origin_utc"] == iso(LAST - pd.DAY_MS - 3 * HOUR_MS) and f["yesterday"]["price"] == 50000 - 108
    assert f["yesterday"]["real"] == {"result": "UP", "move_pct": 2.02} and "real" not in f["latest"]


def test_the_real_result_of_yesterday_does_not_depend_on_one_model(tmp_path):
    f = pd.build(ledger(tmp_path, skip={(27, "C1-chronos3-tiny")}), NOW, lambda: COINS)["forecasts"]["yesterday"]
    assert f["real"] == {"result": "UP", "move_pct": 2.02} and f["models"]["chronos"] == {} and "24h" in f["models"]["timesfm"]


def test_yesterday_without_any_result_has_no_real_value(tmp_path):
    f = pd.build(ledger(tmp_path, skip={(27, m) for m in (*pd.AI.values(), *pd.SIMPLE)}), NOW, lambda: COINS)["forecasts"]["yesterday"]
    assert "real" not in f and f["models"] == {"chronos": {}, "timesfm": {}}


def test_results_compare_all_models_on_the_same_origins(tmp_path):
    # Two origins without one model: no model is counted there.
    r = pd.build(ledger(tmp_path, skip={(30, "C2-timesfm2.5"), (31, "B1-class-prior")}), NOW, lambda: COINS)["results"]
    assert r["24h"]["checks"] == 24 and r["24h"]["right"] == {"chronos": 24, "timesfm": 0, "simple": 0} and r["24h"]["in_range"] == 24
    assert r["1h"] == {"checks": 0, "right": {"chronos": 0, "timesfm": 0, "simple": 0}, "in_range": 0, "days_checked": 0, "days": []}


def test_there_is_one_result_per_day_at_the_fixed_hour(tmp_path):
    r = pd.build(ledger(tmp_path), NOW, lambda: COINS)["results"]["24h"]
    assert [d["origin_utc"] for d in r["days"]] == ["2026-12-23T12:00:00Z"] and r["days_checked"] == 1
    assert r["days"][0] == {"origin_utc": "2026-12-23T12:00:00Z", "real": "UP", "real_pct": 2.02,
                            "chronos": {"call": "UP", "move_pct": 0, "right": True}, "timesfm": {"call": "DOWN", "move_pct": 0, "right": False}}


def test_a_test_model_is_in_a_day_only_with_its_own_forecast_and_result(tmp_path):
    root, o = ledger(tmp_path), pd.DAILY_HOUR * HOUR_MS
    origin = LAST // pd.DAY_MS * pd.DAY_MS - pd.DAY_MS + o
    for name, row in (("forecasts", {"probs": UP, "quantiles": Q}), ("outcomes", {"status": "RESOLVED", "label": "UP", "log_return": 0.02})):
        with (root / name / "BTC/2026-12.jsonl").open("a") as f:
            f.write(json.dumps({"origin_ms": origin, "horizon": "24h", "model": pd.model_one.MODEL, "target_utc": iso(origin + pd.DAY_MS), **row}) + "\n")
    r = pd.build(root, NOW, lambda: COINS)["results"]["24h"]
    assert r["days"][0]["m1"] == {"call": "UP", "right": True} and "maths" not in r["days"][0]
    assert r["right"] == {"chronos": 26, "timesfm": 0, "simple": 0} and pd.DAILY_HOUR % (pd.model_one.STEP_MS // HOUR_MS) == 0


def test_prices_start_with_yesterday_and_a_missed_update_is_visible(tmp_path):
    p = pd.build(ledger(tmp_path, skip={(3, m) for m in (*pd.AI.values(), *pd.SIMPLE)}), NOW, lambda: COINS)
    assert len(p["prices"]) == 109 and p["prices"][-1] == [LAST, 50000] and p["prices"][0][0] == LAST - pd.DAY_MS - 3 * HOUR_MS
    assert len(p["updates"]) == 24 and p["updates"].count(False) == 1 and p["updates"][-4] is False


def test_equal_chances_give_the_same_class_as_the_report():
    # crates/cpx-ledger/src/report.rs uses Rust `max_by`: the last of equal values wins.
    assert [pd.call({"probs": p}) for p in ([0.4, 0.4, 0.2], [0.4, 0.2, 0.4], [0.2, 0.4, 0.4])] == ["DOWN", "NEUTRAL", "NEUTRAL"]


def test_a_missing_price_is_left_out(tmp_path):
    root = ledger(tmp_path)
    csv = root / "candles/hyperliquid-perp/BTC/15m/2026-12.csv"
    csv.write_text("".join(x for x in csv.read_text().splitlines(True) if not x.startswith((f"{LAST - 5 * INTERVAL_MS},", f"{LAST - pd.DAY_MS - 3 * HOUR_MS - INTERVAL_MS},"))))
    p = pd.build(root, NOW, lambda: COINS)
    assert len(p["prices"]) == 107 and p["forecasts"]["yesterday"] is None and p["forecasts"]["latest"]["price"] == 50000


def test_a_missing_ai_forecast_is_left_out(tmp_path):
    f = pd.build(ledger(tmp_path, skip={(0, "C1-chronos3-tiny")}), NOW, lambda: COINS)["forecasts"]["latest"]
    assert f["models"]["chronos"] == {} and "24h" in f["models"]["timesfm"]


@pytest.mark.parametrize("answer", [OSError("secret text"), [], {}, None])
def test_failed_coin_prices_never_stop_the_bitcoin_part(tmp_path, capsys, answer):
    def coins():
        if isinstance(answer, Exception):
            raise answer
        return answer
    page = pd.run(ledger(tmp_path), NOW, coins)
    assert page["coins"] == {} and page["results"]["24h"]["checks"] == 26 and "secret" not in capsys.readouterr().out


def test_only_the_three_coins_with_good_prices_are_shown():
    assert pd.coins_part(COINS) == {"ETH": {"price": 110, "change_24h_pct": 10}, "LINK": {"price": 9, "change_24h_pct": -10}}


def test_the_workflow_step_never_blocks_and_has_no_key():
    steps = yaml.safe_load((Path(__file__).parents[1] / ".github/workflows/collect.yml").read_text())["jobs"]["collect"]["steps"]
    runs = [s.get("run", "") for s in steps]
    i, = [n for n, r in enumerate(runs) if "models.page_data" in r]
    assert steps[i]["continue-on-error"] is True and "env" not in steps[i]
    assert any("cpx-report" in r for r in runs[:i]) and not any("cpx-report" in r for r in runs[i:])
    assert all(any(x in r for r in runs[:i]) for x in ("models.source_weights status", "models.news_recap run"))


def copy_as(root, coin, price=None):
    """The same ledger rows as another coin."""
    for name in ("forecasts", "outcomes"):
        (root / name / coin).mkdir()
        (root / name / coin / "2026-12.jsonl").write_text((root / name / "BTC/2026-12.jsonl").read_text())
    d = root / f"candles/hyperliquid-perp/{coin}/15m"
    d.mkdir(parents=True)
    text = (root / "candles/hyperliquid-perp/BTC/15m/2026-12.csv").read_text()
    d.joinpath("2026-12.csv").write_text(text if price is None else "open_time_ms,close\n" + "".join(
        f"{line.split(',')[0]},{price}\n" for line in text.splitlines()[1:]))


def test_the_graph_has_the_forecasts_of_the_start_of_the_day_and_of_2_hours_ago(tmp_path):
    f = pd.build(ledger(tmp_path), NOW, lambda: COINS)["forecasts"]
    assert (f["today"]["origin_utc"], f["recent"]["origin_utc"]) == ("2026-12-24T00:00:00Z", iso(LAST - 2 * HOUR_MS))
    assert f["today"]["price"] == 50000 - 60 and len(f["today"]["models"]["chronos"]["24h"]["prices"]) == 9


def test_a_missed_first_hour_of_the_day_takes_the_next_forecast(tmp_path):
    f = pd.build(ledger(tmp_path, skip={(15, "C1-chronos3-tiny")}), NOW, lambda: COINS)["forecasts"]
    assert f["today"]["origin_utc"] == "2026-12-24T01:00:00Z"


def test_other_coins_have_the_same_parts_as_bitcoin(tmp_path):
    root = ledger(tmp_path)
    copy_as(root, "ETH")
    page = pd.build(root, NOW, lambda: COINS)
    assert list(page["more"]) == ["ETH"] and page["more"]["ETH"] == {k: page[k] for k in ("prices", "forecasts", "results")}


def test_a_small_price_keeps_its_decimals(tmp_path):
    root = ledger(tmp_path)
    copy_as(root, "LINK", 8.0331)
    got = pd.build(root, NOW, lambda: COINS)["more"]["LINK"]["forecasts"]["latest"]["models"]["chronos"]["24h"]["prices"]
    assert got[4] == 8.0331 and got[0] == round(8.0331 * math.exp(-0.04), 4)


def test_a_broken_or_new_coin_never_stops_bitcoin(tmp_path):
    root = ledger(tmp_path)
    copy_as(root, "ETH")
    (root / "forecasts/HYPE").mkdir()  # no forecast yet
    (root / "candles/hyperliquid-perp/ETH/15m/2026-12.csv").write_text("broken")
    page = pd.build(root, NOW, lambda: COINS)
    assert page["more"] == {} and page["forecasts"]["latest"]["price"] == 50000


def coin_step():
    job = yaml.safe_load((Path(__file__).resolve().parents[1] / ".github/workflows/collect.yml").read_text())["jobs"]["collect"]
    return job, next(s for s in job["steps"] if s.get("name") == "Forecasts for ETH, LINK, HYPE and SOL")


def test_the_coin_step_runs_after_bitcoin_and_fits_in_the_time_of_the_job():
    job, step = coin_step()
    names = [s.get("name") or s.get("run", "") for s in job["steps"]]
    assert step["continue-on-error"] is True and "secrets" not in json.dumps(step) and "cpx-report" not in step["run"]
    assert names.index("./target/release/cpx-report ledger BTC") < names.index(step["name"]) < names.index("Data for the app pages")
    assert sum(s.get("timeout-minutes", 0) for s in job["steps"]) < job["timeout-minutes"]


def test_all_coins_together_fit_in_the_time_of_the_step():
    _, step = coin_step()
    coins = step["run"].split("for coin in ")[1].split(";")[0].split()
    kill, limit = map(int, step["run"].split("timeout -k ")[1].split()[:2])
    assert tuple(coins) == pd.COINS and len(coins) * (limit + kill) + 30 <= step["timeout-minutes"] * 60  # 30 seconds for the copies


def run_coin_step(tmp_path, link_program="", broken="", whole=True):
    """Runs the real step text with fake programs. Each program writes one line. Returns the step result and the ledger."""
    for d in ("candles", "events", "features", "forecasts", "outcomes"):
        (tmp_path / "ledger" / d).mkdir(parents=True)
    (tmp_path / "ledger/events/2026-12.jsonl").write_text("old\n")
    (tmp_path / "ledger/.git").write_text("gitdir: x\n")
    fake = '#!/bin/bash\n[ "$1" = -m ] && shift 2\necho "$2" >> "$1/events/2026-12.jsonl"\n[ "$1/candles" ] && echo "$2" > "$1/candles/$2"\n'
    programs = {"target/release/cpx-collect": fake, "target/release/cpx-forecast": fake, "bin/python": fake + link_program + "\nexit 0\n"}
    if broken:
        programs[f"bin/{broken.split()[0]}"] = "#!/bin/bash\n" + broken.split(" ", 1)[1]
    for name, text in programs.items():
        f = tmp_path / name
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text(text)
        f.chmod(0o755)
    done = subprocess.run(["bash", "-e", "-c", coin_step()[1]["run"]], cwd=tmp_path, capture_output=True, text=True,
                          env={**os.environ, "PATH": f"{tmp_path / 'bin'}:{os.environ['PATH']}"})
    left = sorted(p.name for p in tmp_path.iterdir())
    if not whole:
        return done, left
    assert left == ["bin", "ledger", "target"] and (tmp_path / "ledger/.git").read_text() == "gitdir: x\n", left
    return done, (tmp_path / "ledger/events/2026-12.jsonl").read_text(), sorted(p.name for p in (tmp_path / "ledger/candles").iterdir())


def test_a_failed_coin_leaves_nothing_in_the_ledger_and_the_others_continue(tmp_path):
    # For LINK, the last program stops in the middle of a line.
    done, events, candles = run_coin_step(tmp_path, '[ "$2" = LINK ] && { printf half >> "$1/events/2026-12.jsonl"; exit 1; }')
    assert done.returncode == 1 and "LINK: no complete forecast" in done.stdout and "ETH:" not in done.stdout
    assert events == "old\n" + "ETH\n" * 3 + "HYPE\n" * 3 + "SOL\n" * 3 and candles == ["ETH", "HYPE", "SOL"]


# A full disk: the copy stops after some files, or one of the two renames fails. The first try is ETH.
@pytest.mark.parametrize("broken", [
    'cp n=$(cat n 2>/dev/null); echo x$n > n; [ "$n" ] || { mkdir "${@: -1}/events"; printf half > "${@: -1}/events/2026-12.jsonl"; exit 1; }; [ "$n" = xxx ] && rm n; exec /bin/cp "$@"',
    'mv [ "$3" = ledger ] && [ ! -e ledger/candles/ETH ] && [ -e "$2/candles/ETH" ] && exit 1; exec /bin/mv "$@"',
    'mv [ "$2" = ledger ] && [ -e "${3%.old}/candles/ETH" ] && [ ! -e "${3%.old}/candles/LINK" ] && exit 1; exec /bin/mv "$@"',
])
def test_a_copy_or_rename_that_fails_never_leaves_a_part_of_a_coin(tmp_path, broken):
    done, events, candles = run_coin_step(tmp_path, broken=broken)
    assert done.returncode == 1 and "ETH: no complete forecast" in done.stdout and "LINK:" not in done.stdout
    assert events == "old\n" + "LINK\n" * 3 + "HYPE\n" * 3 + "SOL\n" * 3 and candles == ["HYPE", "LINK", "SOL"]


def test_the_old_ledger_is_never_deleted_when_both_renames_fail(tmp_path):
    # ETH: the new ledger cannot take its place, and the old one cannot come back.
    done, left = run_coin_step(tmp_path, broken='mv [ "$3" = ledger ] && exit 1; exec /bin/mv "$@"', whole=False)
    old = [p for p in left if p.endswith(".old")]
    assert done.returncode != 0 and "ledger" not in left and len(old) == 1 and "LINK:" not in done.stdout
    assert (tmp_path / old[0] / "events/2026-12.jsonl").read_text() == "old\n" and (tmp_path / old[0] / ".git").exists()


def test_a_cleanup_that_fails_keeps_the_new_ledger(tmp_path):
    done, left = run_coin_step(tmp_path, broken='rm case "$2" in *.old) exit 1;; esac; exec /bin/rm "$@"', whole=False)
    assert done.returncode == 0 and "ledger" in left and "no complete forecast" not in done.stdout
    assert (tmp_path / "ledger/events/2026-12.jsonl").read_text() == "old\n" + "ETH\n" * 3 + "LINK\n" * 3 + "HYPE\n" * 3 + "SOL\n" * 3


def store(tmp_path, days, seen="2026-12-24T13:00:00Z", asset="btc", **change):
    """A private ETF store with invented values."""
    s = {"asset_path": asset, "first_seen_utc": seen, "raw_response": {"days": [{"date": d, "netFlowUsdM": v} for d, v in days]}}
    raw = tmp_path / "research/etf/raw"
    raw.mkdir(parents=True, exist_ok=True)
    raw.joinpath(f"{asset}.jsonl").write_text(json.dumps({**s, "days_sha256": days_digest(s), **change}) + "\n")
    return tmp_path / "research"


def weekdays(first, last, value=lambda d: 1.5):
    d, end, out = dt.date.fromisoformat(first), dt.date.fromisoformat(last), []
    while d <= end:
        out.append((d.isoformat(), value(d) if d.weekday() < 5 else 0))
        d += dt.timedelta(days=1)
    return out


def test_etf_totals_have_only_finished_weeks_and_months(tmp_path):
    e = pd.etf_part(store(tmp_path, weekdays("2026-04-15", "2026-12-23")), NOW)["BTC"]
    assert len(e["weeks"]) == 8 and e["weeks"][-1] == ["2026-12-14", 7.5]                       # the week of 21 Dec still runs
    assert [m[0] for m in e["months"]] == [f"2026-{m:02}-01" for m in range(6, 12)]             # December still runs
    assert e["months"][-1][1] == 1.5 * 21


def test_a_new_day_in_a_running_week_changes_nothing_in_public(tmp_path):
    """The ledger keeps every version. If a running total was in it, the difference would be the value of one day."""
    a = pd.etf_part(store(tmp_path, weekdays("2026-06-01", "2026-12-21"), "2026-12-22T13:00:00Z"), NOW)
    b = pd.etf_part(store(tmp_path, weekdays("2026-06-01", "2026-12-23", lambda d: 99 if d >= dt.date(2026, 12, 22) else 1.5)), NOW)
    assert a == b and set(a["BTC"]) == {"weeks", "months"}


def test_a_month_is_built_from_older_and_newer_reads(tmp_path):
    """One read holds about 30 days. The newer read wins on a day that both have, and an older read with a wrong checksum is left out."""
    old = store(tmp_path, weekdays("2026-10-20", "2026-11-18"), "2026-11-19T13:00:00Z")
    raw = old / "etf/raw/btc.jsonl"
    first = raw.read_text()
    store(tmp_path, weekdays("2026-11-16", "2026-12-15", lambda d: 2.0), "2026-12-16T13:00:00Z")
    new = raw.read_text()
    raw.write_text(first + new)
    e = pd.etf_part(old, NOW)["BTC"]
    assert e["months"] == [["2026-11-01", 10 * 1.5 + 11 * 2.0]]                  # 2 to 13 Nov old, from 16 Nov new
    raw.write_text(first.replace('"days_sha256": "', '"days_sha256": "0') + new)
    assert pd.etf_part(old, NOW)["BTC"]["months"] == []


def test_a_week_waits_until_its_last_day_is_published(tmp_path):
    days = weekdays("2026-06-01", "2026-12-20")
    last = lambda seen: pd.etf_part(store(tmp_path, days, seen), NOW)["BTC"]["weeks"][-1][0]
    assert last("2026-12-21T13:00:00Z") == "2026-12-07" and last("2026-12-22T00:10:00Z") == "2026-12-14"


def test_a_holiday_is_normal_but_a_gap_removes_the_total(tmp_path):
    def weeks(*missing):
        days = [(d, None if d in missing else v) for d, v in weekdays("2026-06-01", "2026-12-23")]
        return dict(pd.etf_part(store(tmp_path, days), NOW)["BTC"]["weeks"])
    assert weeks("2026-11-26")["2026-11-23"] == 6.0
    assert "2026-11-23" not in weeks("2026-11-26", "2026-11-27")


def test_a_period_that_starts_before_the_data_is_left_out(tmp_path):
    def first(day):
        e = pd.etf_part(store(tmp_path, weekdays(day, "2026-12-23")), NOW)["BTC"]
        return [e[k][0][0] if e[k] else None for k in ("weeks", "months")]
    assert first("2026-11-03") == ["2026-11-09", None]                        # Tuesday: one weekday late
    assert first("2026-11-04") == ["2026-11-09", None]                        # two weekdays late
    assert first("2026-11-02") == ["2026-11-02", "2026-11-01"]                # 1 Nov is a Sunday: Monday is the first trading day


def test_a_bad_or_missing_private_store_gives_no_etf_and_never_stops_the_page(tmp_path, capsys):
    days = weekdays("2026-06-01", "2026-12-23", lambda d: 4321.5)
    assert pd.etf_part(store(tmp_path, days, days_sha256="0" * 64), NOW) == {}
    store(tmp_path, [("2026-12-22", "4321.5")], asset="eth")
    page = pd.build(ledger(tmp_path), NOW, lambda: COINS, store(tmp_path, days))
    assert set(page["etf"]) == {"BTC"} and "4321" not in capsys.readouterr().out
    assert pd.build(tmp_path, NOW, lambda: COINS, tmp_path / "none")["etf"] == {} == pd.build(tmp_path, NOW, lambda: COINS)["etf"]


def test_the_maths_line_is_there_from_the_first_day_and_reads_no_later_price(monkeypatch):
    """Only prices and the simple model exist: nothing was stored by the maths model itself."""
    end = 1_798_149_600_000
    bars = {end - i * INTERVAL_MS: 50000 + 300 * ((i * 7919) % 13) for i in range(31 * 96 + 97)}
    old = end - 24 * HOUR_MS
    base = {(o, h, "B1-class-prior"): {"origin_ms": o, "horizon": h, "k": 0.4, "sigma": 0.005, "band": 0.01} for o in (end, old) for h in pd.HORIZONS}
    line = lambda b, o: (lambda part: (pd.add_maths(part, base, b), part["models"]["maths"])[1])({"origin_utc": iso(o), "price": b[o], "models": {}})
    assert set(line(bars, end)) == {"1h", "4h", "24h"} and all(len(x["prices"]) == 9 for x in line(bars, end).values())
    assert line({t: p for t, p in bars.items() if t <= old}, old) == line(bars, old)


def test_model_1_has_24_hours_only_and_reads_no_later_price():
    end = 1_798_156_800_000                                             # 25 Dec 2026, 00:00 UTC
    bars = {end - i * INTERVAL_MS: 50000 + 300 * ((i * 7919) % 13) for i in range(-96, 31 * 96 + 97)}
    base = {(o, h, "B1-class-prior"): {"origin_ms": o, "horizon": h, "k": 0.4, "sigma": 0.005, "band": 0.01} for o in (end, end + HOUR_MS) for h in pd.HORIZONS}

    def line(b, o):
        part = {"origin_utc": iso(o), "price": b[o], "models": {}}
        pd.add_model_one(part, base, b)
        return part["models"]

    assert set(line(bars, end)["m1"]) == {"24h"} and len(line(bars, end)["m1"]["24h"]["prices"]) == 9
    assert line({t: p for t, p in bars.items() if t <= end}, end) == line(bars, end)
    assert line(bars, end + HOUR_MS) == {}
    pd.add_model_one(None, base, bars)


def test_every_coin_gets_both_test_lines_and_a_fault_in_one_never_stops_the_page(tmp_path, monkeypatch, capsys):
    seen = []
    monkeypatch.setattr(pd, "add_maths", lambda part, f, b: seen.append(part))

    def broken(part, f, b):
        raise ValueError("secret 123.45")

    broken.__name__ = "add_model_one"
    monkeypatch.setattr(pd, "add_model_one", broken)
    root = ledger(tmp_path)
    for kind in ("forecasts", "outcomes"):
        if (root / kind / "BTC").is_dir():
            shutil.copytree(root / kind / "BTC", root / kind / "ETH", dirs_exist_ok=True)
    shutil.copytree(root / "candles" / "hyperliquid-perp" / "BTC", root / "candles" / "hyperliquid-perp" / "ETH", dirs_exist_ok=True)
    page = pd.build(root, NOW, lambda: COINS)
    out = capsys.readouterr().out
    assert "ETH" in page["more"] and len(seen) == 8 and "ETH add_model_one left out" in out and "123.45" not in out


def test_the_test_lines_are_not_in_the_results_and_need_the_simple_forecast(tmp_path, monkeypatch, capsys):
    assert pd.price_stats.MODEL not in pd.AI.values()                 # the results compare the same models as before
    part = {"origin_utc": iso(1_798_149_600_000), "price": 1.0, "models": {}}
    pd.add_maths(part, {}, {})
    assert part["models"] == {}


@pytest.mark.parametrize("part", ["trend", "bottom"])
def test_a_daily_card_is_added_and_a_fault_never_stops_the_page(tmp_path, monkeypatch, capsys, part):
    module = {"trend": pd.trend_card, "bottom": pd.bottom_card}[part]
    monkeypatch.setattr(module, "current", lambda root, now: {"day": "2026-12-23"})
    assert pd.build(ledger(tmp_path), NOW, lambda: COINS)[part] == {"day": "2026-12-23"}

    def broken(root, now):
        raise RuntimeError("secret 123.45")

    monkeypatch.setattr(module, "current", broken)
    page = pd.build(tmp_path, NOW, lambda: COINS)
    assert page[part] is None and page["forecasts"]["latest"] and "123.45" not in capsys.readouterr().out


def test_a_trend_that_cannot_start_does_not_stop_the_page(tmp_path):
    """The hourly run of 25 Dec 2026: a private folder with the name `research` took the place of ours."""
    root, code = ledger(tmp_path / "ledger"), tmp_path / "code"
    shutil.copytree(Path(pd.__file__).parent, code / "models")
    (code / "research").mkdir()
    run = "import datetime as dt; from models import page_data as pd; from pathlib import Path; " \
          f"pd.run(Path({str(root)!r}), dt.datetime.fromisoformat({NOW.isoformat()!r}), lambda: [])"
    done = subprocess.run([sys.executable, "-c", run], cwd=code, capture_output=True, text=True, timeout=60)
    assert done.returncode == 0, done.stderr[-800:]
    page = json.loads((root / "summary.json").read_text())["page"]
    assert page["trend"] is None and page["bottom"] is None and page["forecasts"]["latest"] and "trend cannot start" in done.stdout


def test_the_test_models_are_compared_with_chronos_on_their_own_origins():
    # Owner decision 194. Q1 has three forecasts: one is finished for all models, one has no result yet, one has no Chronos forecast.
    q1, c1, day = "Q1-price-stats", "C1-chronos3-tiny", pd.DAY_MS
    f, o = {}, {}
    for origin in (0, day, 2 * day):
        for m in (q1, c1, *pd.SIMPLE):
            if (origin, m) == (2 * day, c1):
                continue
            probs = [0.6, 0.2, 0.2] if m in (q1, "B1-class-prior") else [0.2, 0.6, 0.2]
            f[origin, "24h", m] = {"probs": probs, "quantiles": Q if m == c1 else [x / 10 for x in Q], "target_utc": iso(origin + day)}
            if origin != day:
                o[origin, "24h", m] = {"label": "UP", "log_return": 0.02}
    t = pd.tests_part(f, o, "24h")
    assert t == {"maths": {"checks": 1, "days": 1, "first_utc": iso(day), "right": {"model": 1, "chronos": 0, "simple": 1},
                           "in_range": {"model": 0, "chronos": 1}}}
    assert pd.tests_part(f, {}, "24h")["maths"]["checks"] == 0 and pd.tests_part(f, o, "1h") == {}


def test_a_result_that_is_withdrawn_later_does_not_count(tmp_path):
    root = ledger(tmp_path)
    before = pd.build(root, NOW, lambda: COINS)["results"]["24h"]["checks"]
    file = root / "outcomes/BTC/2026-12.jsonl"
    row = next(o for o in map(json.loads, file.read_text().splitlines()) if o["model"] == pd.AI["chronos"])
    with file.open("a") as f:
        f.write(json.dumps({**row, "status": "UNRESOLVED", "label": None, "log_return": None}) + "\n")
    assert pd.build(root, NOW, lambda: COINS)["results"]["24h"]["checks"] == before - 1


def test_the_market_row_never_stops_the_page(tmp_path):
    def broken(body):
        raise OSError("no answer")
    root = ledger(tmp_path)
    assert pd.run(root, NOW, lambda: COINS, market=broken)["crowd"] is None and not (root / "context/market").exists()
