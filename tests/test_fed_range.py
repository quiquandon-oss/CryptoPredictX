"""The wider test range after a US central bank decision. Made-up forecasts only."""
import datetime as dt
import json
import re
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest

from models import fed_range as fr
from models import page_data as pd
from models.challengers import CLASSES, HOUR_MS, LEVELS, append, class_probs, iso, read_jsonl

ROOT = Path(__file__).resolve().parents[1]
AT = fr.TIMES[0]
Q = {"1h": [-0.006, -0.004, -0.002, -0.001, 0.001, 0.002, 0.004, 0.006, 0.009], "4h": [-0.012, -0.008, -0.005, -0.002, 0.001, 0.003, 0.006, 0.01, 0.016],
     "24h": [-0.04, -0.03, -0.02, -0.01, 0.0, 0.01, 0.02, 0.03, 0.04]}


def ledger(root, origin, horizons=("1h", "4h", "24h")):
    append(root / "forecasts" / "BTC" / "x.jsonl", [{
        "origin_ms": origin, "origin_utc": iso(origin), "data_cutoff_utc": iso(origin), "created_at": iso(origin), "asset": "BTC", "source": "hyperliquid-perp",
        "horizon": h, "n_bars": 96, "target_utc": iso(origin + int(h[:-1]) * HOUR_MS), "model": fr.BASE, "classes": CLASSES, "probs": [0.3, 0.3, 0.4],
        "k": 0.4, "sigma": 0.002, "band": 0.003, "n_train": 175, "protocol": "p", "quantile_levels": LEVELS, "quantiles": Q[h]} for h in horizons])
    return root


def run(root, now):
    assert fr.main(["x", str(root)], clock=lambda: now) == 0
    return [f for f in read_jsonl(root / "forecasts" / "BTC") if f["model"] == fr.MODEL]


def test_the_dates_are_14_00_in_new_york_and_the_app_has_the_same_list():
    site = (ROOT / "site/index.html").read_text()
    assert json.loads(re.search(r"const FED=(\[[^\]]*\]);", site)[1]) == list(fr.DECISIONS)
    assert not any(d.startswith("2027-10") for d in fr.DECISIONS)                # a strategy meeting without a decision
    assert fr.TIMES == sorted(fr.TIMES) and len(fr.TIMES) == 8
    for t in fr.TIMES:
        local = dt.datetime.fromtimestamp(t / 1000, ZoneInfo("America/New_York"))
        assert (local.hour, local.minute, local.weekday()) == (14, 0, 2)          # a Wednesday


@pytest.mark.parametrize("before, want", [(-1, []), (0, ["1h", "4h"]), (1, ["4h"]), (3, ["4h"]), (4, []), (24, [])])
def test_only_a_decision_inside_the_forecast_gives_a_range(tmp_path, before, want):
    origin = AT - before * HOUR_MS
    assert [f["horizon"] for f in run(ledger(tmp_path, origin), origin + 12 * 60_000)] == want


def test_the_middle_stays_and_the_record_is_complete_and_written_once(tmp_path):
    root = ledger(tmp_path, AT)
    rows = run(root, AT + 12 * 60_000)
    assert run(root, AT + 20 * 60_000) == rows
    for f, factor in zip(rows, (1.6, 1.5), strict=True):
        q, b = f["quantiles"], Q[f["horizon"]]
        assert q[4] == b[4] and [x - q[4] for x in q] == pytest.approx([factor * (x - b[4]) for x in b], abs=1e-7)
        assert f["probs"] == class_probs(q, 0.003) and sum(f["probs"]) == pytest.approx(1) and f["factor"] == factor
        assert f["decision_utc"] == "2027-01-27T19:00:00Z" and f["base_model"] == fr.BASE and f["experimental"] is True
        assert f["target_utc"] == iso(AT + int(f["horizon"][:-1]) * HOUR_MS) and f["created_at"] == iso(AT + 12 * 60_000)
    assert [f["quantiles"] for f in read_jsonl(root / "forecasts" / "BTC") if f["model"] == fr.BASE] == list(Q.values())


def test_a_late_run_writes_nothing_and_a_missing_chronos_forecast_is_noted_once(tmp_path):
    assert run(ledger(tmp_path / "a", AT), AT + 46 * 60_000) == []
    root = ledger(tmp_path / "b", AT, ("1h",))
    assert [f["horizon"] for f in run(root, AT + 60_000)] == ["1h"]
    run(root, AT + 120_000)
    events = read_jsonl(root / "events")
    assert len(events) == 1 and events[0]["models"] == [fr.MODEL] and "4h" in events[0]["reason"]


def test_an_empty_ledger_is_no_fault_and_the_end_of_the_list_gives_a_warning(tmp_path, capsys):
    assert run(tmp_path, AT) == [] and "::warning::" not in capsys.readouterr().out
    run(tmp_path, fr.TIMES[-1] + 1)
    assert "::warning::" in capsys.readouterr().out


def test_the_page_gets_the_stored_range_only(tmp_path):
    rows = run(ledger(tmp_path, AT), AT + 60_000)
    forecasts = {(f["origin_ms"], f["horizon"], f["model"]): f for f in rows}
    part = {"origin_utc": iso(AT), "price": 50000.0, "models": {}}
    pd.add_decision(part, forecasts, {})
    assert part["decision"]["at"] == "2027-01-27T19:00:00Z" and set(part["decision"]["ranges"]) == {"1h", "4h"} and part["models"] == {}
    low, high = part["decision"]["ranges"]["4h"]
    assert low == pytest.approx(50000 * 2.718281828 ** (0.001 - 1.5 * 0.013), abs=0.1) and high > 50000
    other = {"origin_utc": iso(AT + HOUR_MS), "price": 50000.0, "models": {}}
    pd.add_decision(other, forecasts, {})
    pd.add_decision(None, forecasts, {})
    assert "decision" not in other and fr.MODEL not in pd.AI.values()


def test_the_hourly_job_runs_it_after_chronos_and_before_the_report():
    text = (ROOT / ".github/workflows/collect.yml").read_text()
    assert text.index("models.challengers ledger BTC") < text.index("models.fed_range ledger") < text.index("cpx-report ledger BTC")
