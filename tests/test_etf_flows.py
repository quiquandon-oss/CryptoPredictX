import json
import time
from datetime import datetime, timedelta, timezone

from models import etf_flows
from models.etf_features import days_digest, features


def ms(text):
    return int(datetime.fromisoformat(text).replace(tzinfo=timezone.utc).timestamp() * 1000)


def snap(asset_path, first_seen, days):
    s = {"asset_path": asset_path, "first_seen_utc": first_seen,
         "raw_response": {"days": [{"date": d, "netFlowUsdM": v} for d, v in days]}}
    s["days_sha256"] = days_digest(s)
    return s


# LINK: trading days only. 2026-12-18 is a Friday, 2026-12-21 a Monday.
LINK_DAYS = [("2026-12-14", 1.0), ("2026-12-15", 2.0), ("2026-12-16", 3.0),
             ("2026-12-17", 4.0), ("2026-12-18", 5.0)]


def test_link_windows_are_trading_days_and_age_is_calendar_days():
    f = features([snap("link", "2026-12-19T06:00:00Z", LINK_DAYS)], "link", ms("2026-12-21T12:00:00"))
    assert f["status"] == "OK"
    assert (f["flow_1d_usd_m"], f["flow_3d_usd_m"], f["flow_5d_usd_m"]) == (5.0, 12.0, 15.0)
    assert f["last_flow_age_days"] == 3


def _setup(tmp_path, snaps):
    origin = (int(time.time()) // 900) * 900 * 1000
    fc = tmp_path / "ledger" / "forecasts" / "BTC"
    fc.mkdir(parents=True)
    (fc / "2026-01.jsonl").write_text(json.dumps({"origin_ms": origin}) + "\n")
    raw = tmp_path / "research" / "etf" / "raw"
    raw.mkdir(parents=True)
    (raw / "2026-01.jsonl").write_text("".join(json.dumps(s) + "\n" for s in snaps))
    return tmp_path / "ledger", tmp_path / "research"


def _rows(root, asset):
    return [json.loads(line) for f in (root / "features" / "etf" / asset).glob("*.jsonl")
            for line in f.read_text().splitlines()]


def _recent(asset_path):
    now = datetime.now(timezone.utc)
    days = [((now - timedelta(days=n)).date().isoformat(), 10.0 * n) for n in (5, 4, 3, 2, 1)]
    return snap(asset_path, (now - timedelta(hours=1)).strftime("%Y-%m-%dT%H:%M:%SZ"), days)


def test_one_row_per_asset_and_origin_without_raw_fields(tmp_path):
    root, research = _setup(tmp_path, [_recent("hyp"), _recent("link")])
    for _ in range(2):
        assert etf_flows.main(["x", str(root), str(research), "HYPE", "LINK"]) == 0
    for asset, path in (("HYPE", "hyp"), ("LINK", "link")):
        rows = _rows(root, asset)
        assert len(rows) == 1 and rows[0]["asset_path"] == path and rows[0]["asset"] == asset
        assert "raw_response" not in json.dumps(rows) and "netFlowUsdM" not in json.dumps(rows)
    assert not (root / "forecasts" / "HYPE").exists()


def test_missing_snapshot_is_not_ok_and_has_no_values(tmp_path):
    root, research = _setup(tmp_path, [])
    assert etf_flows.main(["x", str(root), str(research), "HYPE"]) == 0
    row = _rows(root, "HYPE")[0]
    assert row["status"] == "NO_DATA" and row["flow_3d_usd_m"] is None


def test_a_failing_asset_does_not_stop_the_next_or_print_values(tmp_path, capsys):
    bad = _recent("hyp")
    bad["raw_response"] = {"secret-value": 1}
    root, research = _setup(tmp_path, [bad, _recent("link")])
    assert etf_flows.main(["x", str(root), str(research), "HYPE", "LINK"]) == 1
    assert _rows(root, "LINK")[0]["status"] == "OK"
    assert "secret-value" not in capsys.readouterr().out


def test_no_current_origin_writes_nothing(tmp_path):
    (tmp_path / "ledger").mkdir()
    assert etf_flows.main(["x", str(tmp_path / "ledger"), str(tmp_path), "HYPE"]) == 0
    assert not (tmp_path / "ledger" / "features").exists()


def test_guard_rejects_extra_or_nested_fields_in_etf_rows():
    import pytest
    from scripts.ledger_integrity import IntegrityError, _check_etf_feature_rows
    _check_etf_feature_rows(b'{"asset":"HYPE","status":"NO_DATA"}\n', "features/etf/HYPE/x.jsonl")
    _check_etf_feature_rows(b'{"flow_3d_usd_m":-250}\n{"flow_3d_usd_m":0}\n', "features/etf/BTC/x.jsonl")
    for line in (b'{"netFlowUsdM":1}\n', b'{"status":{"days":[1]}}\n', b'{"flow_1d_usd_m":250}\n', b'{"flow_5d_usd_m":null}\n',
                 b'{"flow_3d_usd_m":251}\n', b'{"flow_3d_usd_m":88.4}\n', b'{"flow_3d_usd_m":250.0}\n'):
        with pytest.raises(IntegrityError):
            _check_etf_feature_rows(line, "features/etf/LINK/x.jsonl")


def test_workflow_cannot_report_a_failed_feature_step_as_success():
    from pathlib import Path
    import yaml
    wf = yaml.safe_load((Path(__file__).parents[1] / ".github/workflows/collect.yml").read_text())
    jobs = wf["jobs"]
    step = next(s for s in jobs["collect"]["steps"] if s.get("id") == "etf_alt")
    assert "etf_flows" in step["run"]
    output = jobs["collect"]["outputs"]["etf_alt"]
    assert "steps.etf_alt.outcome != 'success'" in output and "'failed'" in output
    status = jobs["etf-alt-status"]
    assert status["needs"] == ["collect", "publish"]
    assert "needs.collect.outputs.etf_alt == 'failed'" in status["if"]
    assert "exit 1" in status["steps"][0]["run"]
    assert "continue-on-error" not in status and "continue-on-error" not in status["steps"][0]
    assert "etf-alt-status" not in jobs["publish"]["needs"]
