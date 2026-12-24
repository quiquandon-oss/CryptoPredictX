"""Data for the new app pages: calculated only from the ledger and one public price call."""
import datetime as dt
import json
import math
from pathlib import Path

import pytest
import yaml

from models import page_data as pd
from models.challengers import HOUR_MS, INTERVAL_MS, iso

NOW = dt.datetime(2026, 12, 24, 15, 11, tzinfo=dt.timezone.utc)
LAST = int(NOW.timestamp() * 1000) // HOUR_MS * HOUR_MS
UP, DOWN, FLAT = [0.6, 0.3, 0.1], [0.2, 0.5, 0.3], [0.1, 0.2, 0.7]
REST = {"asset": "BTC", "sources": {"rows": [1]}, "news": {"rows": [2]}}
Q = [x / 100 for x in range(-4, 5)]
COINS = [{"universe": [{"name": n} for n in ("BTC", "ETH", "LINK", "HYPE")]},
         [{"markPx": "110", "prevDayPx": "100"}, {"markPx": "110", "prevDayPx": "100"},
          {"markPx": "9", "prevDayPx": "10"}, {"markPx": "1", "prevDayPx": None}]]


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
    assert f["yesterday"]["origin_utc"] == iso(LAST - pd.DAY_MS) and f["yesterday"]["price"] == 50000 - 96
    assert f["yesterday"]["real"] == {"result": "UP", "move_pct": 2.02} and "real" not in f["latest"]


def test_the_real_result_of_yesterday_does_not_depend_on_one_model(tmp_path):
    f = pd.build(ledger(tmp_path, skip={(24, "C1-chronos3-tiny")}), NOW, lambda: COINS)["forecasts"]["yesterday"]
    assert f["real"] == {"result": "UP", "move_pct": 2.02} and f["models"]["chronos"] == {} and "24h" in f["models"]["timesfm"]


def test_yesterday_without_any_result_has_no_real_value(tmp_path):
    f = pd.build(ledger(tmp_path, skip={(24, m) for m in (*pd.AI.values(), *pd.SIMPLE)}), NOW, lambda: COINS)["forecasts"]["yesterday"]
    assert "real" not in f and f["models"] == {"chronos": {}, "timesfm": {}}


def test_results_compare_all_models_on_the_same_origins(tmp_path):
    # Two origins without one model: no model is counted there.
    r = pd.build(ledger(tmp_path, skip={(30, "C2-timesfm2.5"), (31, "B1-class-prior")}), NOW, lambda: COINS)["results"]
    assert r["24h"]["checks"] == 24 and r["24h"]["right"] == {"chronos": 24, "timesfm": 0, "simple": 0} and r["24h"]["in_range"] == 24
    assert r["1h"] == {"checks": 0, "right": {"chronos": 0, "timesfm": 0, "simple": 0}, "in_range": 0, "days_checked": 0, "days": []}


def test_there_is_one_result_per_day_at_the_fixed_hour(tmp_path):
    r = pd.build(ledger(tmp_path), NOW, lambda: COINS)["results"]["24h"]
    assert [d["origin_utc"] for d in r["days"]] == ["2026-12-22T15:00:00Z", "2026-12-23T15:00:00Z"] and r["days_checked"] == 2
    assert r["days"][0] == {"origin_utc": "2026-12-22T15:00:00Z", "real": "UP", "real_pct": 2.02,
                            "chronos": {"call": "UP", "move_pct": 0, "right": True}, "timesfm": {"call": "DOWN", "move_pct": 0, "right": False}}


def test_prices_cover_24_hours_and_a_missed_update_is_visible(tmp_path):
    p = pd.build(ledger(tmp_path, skip={(3, m) for m in (*pd.AI.values(), *pd.SIMPLE)}), NOW, lambda: COINS)
    assert len(p["prices"]) == 97 and p["prices"][-1] == [LAST, 50000] and p["prices"][0][0] == LAST - pd.DAY_MS
    assert len(p["updates"]) == 24 and p["updates"].count(False) == 1 and p["updates"][-4] is False


def test_equal_chances_give_the_same_class_as_the_report():
    # crates/cpx-ledger/src/report.rs uses Rust `max_by`: the last of equal values wins.
    assert [pd.call({"probs": p}) for p in ([0.4, 0.4, 0.2], [0.4, 0.2, 0.4], [0.2, 0.4, 0.4])] == ["DOWN", "NEUTRAL", "NEUTRAL"]


def test_a_missing_price_is_left_out(tmp_path):
    root = ledger(tmp_path)
    csv = root / "candles/hyperliquid-perp/BTC/15m/2026-12.csv"
    csv.write_text("".join(x for x in csv.read_text().splitlines(True) if not x.startswith((f"{LAST - 5 * INTERVAL_MS},", f"{LAST - pd.DAY_MS - INTERVAL_MS},"))))
    p = pd.build(root, NOW, lambda: COINS)
    assert len(p["prices"]) == 95 and p["forecasts"]["yesterday"] is None and p["forecasts"]["latest"]["price"] == 50000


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
