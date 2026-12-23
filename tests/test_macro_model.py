import json
import time
from pathlib import Path
from datetime import date, datetime, timedelta, timezone

import pytest

from models import macro_features as mf
from models import macro_model as mm


def _weekdays(end: date, n: int):
    out, d = [], end
    while len(out) < n:
        if d.weekday() < 5:
            out.append(d)
        d -= timedelta(days=1)
    return sorted(out)


def snap(retrieved: str, end="2026-12-18", n=10, ust10=None, ust2=None, ecb10=None, sha="a" * 64):
    days = _weekdays(date.fromisoformat(end), n)
    ust10 = ust10 or [f"{4.00 + 0.02 * i:.2f}" for i in range(n)]
    ust2 = ust2 or [f"{3.50 + 0.01 * i:.2f}" for i in range(n)]
    ecb10 = ecb10 or [f"{2.50 + 0.01 * i:.2f}" for i in range(n)]
    def obs(vals, extra=None):
        return [{"observation_date": d.isoformat(), "value": v, **(extra or {})}
                for d, v in zip(days, vals)]
    return {"schema": "cpx-macro-snapshot/2", "retrieved_at_utc": retrieved,
            "range": {"start": "x", "end": "y"},
            "series": [
                {"source": "U.S. Treasury", "tenor": "10Y", "observations": obs(ust10, {"raw_response_sha256": sha})},
                {"source": "U.S. Treasury", "tenor": "2Y", "observations": obs(ust2, {"raw_response_sha256": "b" * 64})},
                {"source": "ECB", "tenor": "10Y", "raw_response_sha256": "c" * 64,
                 "observations": obs(ecb10, {"obs_status": "A"})},
            ]}


def ms(text: str) -> int:
    return int(datetime.fromisoformat(text.replace("Z", "+00:00")).timestamp() * 1000)


ORIGIN = ms("2026-12-19T12:00:00Z")   # Saturday; last Treasury obs Fri 12-18 published 23:00 on 12-18


def test_features_use_treasury_changes_and_record_hashes():
    f = mf.features([snap("2026-12-19T00:30:00Z")], ORIGIN)
    assert f["status"] == "OK"
    assert f["d10y_5d_pp"] == pytest.approx(0.10)
    assert f["spread_10y2y_pp"] == pytest.approx(0.50 + 0.01 * 9, abs=1e-6)
    assert f["latest_obs_date"] == "2026-12-18" and f["age_days"] == 1
    assert f["ust_10y_sha256"] == "a" * 64 and f["ust_2y_sha256"] == "b" * 64
    assert f["ecb_d10y_5d_pp"] == pytest.approx(0.05)


def test_snapshot_retrieved_after_origin_is_invisible():
    # Back-filled or later snapshot cannot leak into an earlier origin.
    f = mf.features([snap("2026-12-19T12:00:01Z")], ORIGIN)
    assert f["status"] == "INSUFFICIENT_HISTORY" and f["n_obs"] == 0


def test_observation_not_yet_available_is_excluded_at_the_boundary():
    s = snap("2026-12-18T00:00:00Z")           # retrieved before any availability time
    before, at = ms("2026-12-18T22:59:59Z"), ms("2026-12-18T23:00:00Z")
    assert mf.features([s], before)["latest_obs_date"] == "2026-12-17"
    assert mf.features([s], at)["latest_obs_date"] == "2026-12-18"


def test_ecb_availability_is_next_weekday_1300_utc():
    assert mf.available_at("ECB", date(2026, 12, 18)) == datetime(2026, 12, 21, 13, 0, tzinfo=timezone.utc)
    assert mf.available_at("ECB", date(2026, 12, 17)) == datetime(2026, 12, 18, 13, 0, tzinfo=timezone.utc)
    assert mf.available_at("U.S. Treasury", date(2026, 12, 18)) == datetime(2026, 12, 18, 23, 0, tzinfo=timezone.utc)
    f = mf.features([snap("2026-12-18T00:00:00Z", ecb10=[f"{2.5 + 0.01 * i:.2f}" for i in range(10)])], ORIGIN)
    assert f["ecb_d10y_5d_pp"] is not None   # ECB history through 12-17 is enough


def test_latest_visible_vintage_wins_and_revisions_are_counted():
    first = snap("2026-12-18T00:00:00Z")
    revised = snap("2026-12-19T01:00:00Z", ust10=[f"{4.00 + 0.02 * i:.2f}" for i in range(9)] + ["9.99"])
    f = mf.features([first, revised], ORIGIN)
    assert f["revisions_seen"] == 1
    assert f["d10y_5d_pp"] == pytest.approx(9.99 - 4.08, abs=1e-6)   # revised last value, index 4 base
    only_first = mf.features([first, revised], ms("2026-12-18T23:30:00Z"))
    assert only_first["revisions_seen"] == 0


@pytest.mark.parametrize("bad", ["NaN", "Infinity", "-Infinity", "abc", "", "99999", "-50"])
def test_malformed_or_out_of_range_values_make_the_snapshot_invalid(bad):
    vals = [f"{4.00 + 0.02 * i:.2f}" for i in range(9)] + [bad]
    f = mf.features([snap("2026-12-19T00:30:00Z", ust10=vals)], ORIGIN)
    assert f["status"] == "SNAPSHOT_INVALID"
    assert bad == "" or bad not in f["invalid_reason"]      # fixed text, never quotes the value


@pytest.mark.parametrize("status", ["E", "M", "", None])
def test_non_final_ecb_status_blocks_only_the_ecb_change(status):
    s = snap("2026-12-19T00:30:00Z")
    s["series"][2]["observations"][-2]["obs_status"] = status
    f = mf.features([s], ORIGIN)
    assert f["status"] == "OK" and f["d10y_5d_pp"] is not None
    assert f["ecb_d10y_5d_pp"] is None and f["ecb_non_final_obs"] == 1


def test_latest_vintage_status_applies():
    first = snap("2026-12-18T00:00:00Z")
    first["series"][2]["observations"][-3]["obs_status"] = "E"
    f = mf.features([first, snap("2026-12-19T00:30:00Z")], ORIGIN)
    assert f["ecb_non_final_obs"] == 0 and f["ecb_d10y_5d_pp"] is not None


@pytest.mark.parametrize("index", [-2, -4])   # -1 is not yet available at ORIGIN
def test_later_missing_ecb_value_does_not_leave_the_older_final_one_in_use(index):
    first = snap("2026-12-18T00:00:00Z")
    later = snap("2026-12-19T00:30:00Z")
    row = later["series"][2]["observations"].pop(index)
    later["series"][2]["missing_dates"] = [row["observation_date"]]
    f = mf.features([first, later], ORIGIN)
    assert f["status"] == "OK" and f["ecb_d10y_5d_pp"] is None and f["ecb_non_final_obs"] == 1


def test_later_blank_ecb_status_overrides_an_earlier_final_one():
    later = snap("2026-12-19T00:30:00Z")
    del later["series"][2]["observations"][-2]["obs_status"]
    f = mf.features([snap("2026-12-18T00:00:00Z"), later], ORIGIN)
    assert f["ecb_d10y_5d_pp"] is None and f["ecb_non_final_obs"] == 1


def test_non_text_value_and_wrong_schema_and_duplicates_are_invalid():
    s = snap("2026-12-19T00:30:00Z")
    s["series"][0]["observations"][0]["value"] = 4.0
    assert mf.features([s], ORIGIN)["status"] == "SNAPSHOT_INVALID"
    s = snap("2026-12-19T00:30:00Z")
    s["schema"] = "other/9"
    assert mf.features([s], ORIGIN)["status"] == "SNAPSHOT_INVALID"
    s = snap("2026-12-19T00:30:00Z")
    s["series"][0]["observations"].append(dict(s["series"][0]["observations"][0]))
    assert mf.features([s], ORIGIN)["status"] == "SNAPSHOT_INVALID"
    s = snap("2026-12-19T00:30:00Z")
    s["retrieved_at_utc"] = "2026-12-19T00:30:00"
    assert mf.features([s], ORIGIN)["status"] == "SNAPSHOT_INVALID"


def test_too_little_history_is_not_filled():
    f = mf.features([snap("2026-12-19T00:30:00Z", n=5)], ORIGIN)
    assert f["status"] == "INSUFFICIENT_HISTORY" and f["d10y_5d_pp"] is None


def test_tilt_direction_bounds_and_sum():
    base = [0.32, 0.34, 0.34]
    rise, fall = mm.tilt(base, 1.0), mm.tilt(base, -1.0)
    assert rise[0] < base[0] and rise[1] > base[1] and rise[2] == base[2]
    assert fall[0] > base[0] and fall[1] < base[1]
    assert mm.tilt(base, 0.0) == base
    assert abs(sum(rise) - 1) < 1e-9 and abs(sum(fall) - 1) < 1e-9
    assert max(abs(a - b) for a, b in zip(rise, base)) <= mm.TILT_MAX + 1e-9
    assert mm.tilt([0.98, 0.01, 0.01], 1e9)[0] >= 0.01 - 1e-9


def test_stale_data_gives_a_reason():
    f = mf.features([snap("2026-12-19T00:30:00Z")], ms("2026-12-26T12:00:00Z"))
    assert "stale" in (mm.unavailable_reason(f) or "")
    ok = mf.features([snap("2026-12-19T00:30:00Z")], ORIGIN)
    assert mm.unavailable_reason(ok) is None


def _setup(tmp_path, origin, retrieved):
    fc = tmp_path / "ledger" / "forecasts" / "BTC"
    fc.mkdir(parents=True)
    row = {"origin_ms": origin, "horizon": "24h", "model": "B1-class-prior",
           "probs": [0.32, 0.34, 0.34], "n_bars": 96, "target_utc": "x", "k": 1.0,
           "sigma": 0.01, "band": 0.001, "n_train": 100}
    (fc / f"{time.strftime('%Y-%m', time.gmtime(origin / 1000))}.jsonl").write_text(json.dumps(row) + "\n")
    raw = tmp_path / "research" / "macro" / "raw"
    raw.mkdir(parents=True)
    (raw / "2026-12.jsonl").write_text(json.dumps(retrieved) + "\n")
    return tmp_path / "ledger", tmp_path / "research"


def _recent_origin():
    return (int(time.time()) // 900) * 900 * 1000


def _fresh_snapshot():
    today = datetime.now(timezone.utc).date()
    end = today - timedelta(days=1)
    while end.weekday() >= 5:
        end -= timedelta(days=1)
    return snap("2020-01-01T00:00:00Z", end=end.isoformat())


def test_disabled_by_default_writes_nothing(tmp_path, monkeypatch):
    monkeypatch.delenv("CPX_M1_ENABLED", raising=False)
    root, research = _setup(tmp_path, _recent_origin(), _fresh_snapshot())
    before = sorted(p.name for p in tmp_path.rglob("*") if p.is_file())
    assert mm.main(["x", str(root), str(research)]) == 0
    assert sorted(p.name for p in tmp_path.rglob("*") if p.is_file()) == before


def test_enabled_run_is_idempotent_and_writes_only_derived_values(tmp_path, monkeypatch):
    monkeypatch.setenv("CPX_M1_ENABLED", "1")
    root, research = _setup(tmp_path, _recent_origin(), _fresh_snapshot())
    for _ in range(2):
        assert mm.main(["x", str(root), str(research)]) == 0
    rows = [json.loads(l) for f in (root / "forecasts" / "BTC").glob("*.jsonl") for l in f.read_text().splitlines()]
    assert sum(r["model"] == mm.MODEL for r in rows) == 1
    text = "".join(f.read_text() for f in (root / "features" / "macro" / "BTC").glob("*.jsonl"))
    assert text.count("\n") == 1
    assert '"observations"' not in text and '"value"' not in text and "series" not in text


def test_stale_store_records_one_no_prediction_event(tmp_path, monkeypatch):
    monkeypatch.setenv("CPX_M1_ENABLED", "1")
    old = snap("2020-01-01T00:00:00Z", end="2026-01-02")
    root, research = _setup(tmp_path, _recent_origin(), old)
    for _ in range(2):
        assert mm.main(["x", str(root), str(research)]) == 0
    events = [json.loads(l) for f in (root / "events").glob("*.jsonl") for l in f.read_text().splitlines()]
    assert len(events) == 1 and events[0]["type"] == "no_prediction" and events[0]["models"] == [mm.MODEL]
    assert not any(r["model"] == mm.MODEL for f in (root / "forecasts" / "BTC").glob("*.jsonl")
                   for r in map(json.loads, f.read_text().splitlines()))


def test_late_snapshot_recovers_the_same_origin(tmp_path, monkeypatch):
    monkeypatch.setenv("CPX_M1_ENABLED", "1")
    origin = _recent_origin()
    root, research = _setup(tmp_path, origin, snap("2020-01-01T00:00:00Z", n=3,
                                                   end=_fresh_snapshot()["series"][0]["observations"][-1]["observation_date"]))
    assert mm.main(["x", str(root), str(research)]) == 0
    assert not list((root / "features").glob("**/*.jsonl")), "a failed evaluation stores no feature row"
    events = [json.loads(l) for f in (root / "events").glob("*.jsonl") for l in f.read_text().splitlines()]
    assert len(events) == 1 and "insufficient" in events[0]["reason"]
    # enough history arrives later, within the same origin window
    (research / "macro" / "raw" / "2026-12.jsonl").write_text(json.dumps(_fresh_snapshot()) + "\n")
    assert mm.main(["x", str(root), str(research)]) == 0
    rows = [json.loads(l) for f in (root / "forecasts" / "BTC").glob("*.jsonl") for l in f.read_text().splitlines()]
    assert sum(r["model"] == mm.MODEL for r in rows) == 1
    assert len(list((root / "features" / "macro" / "BTC").glob("*.jsonl"))) == 1


def test_no_prediction_event_is_per_asset_and_origin(tmp_path, monkeypatch):
    monkeypatch.setenv("CPX_M1_ENABLED", "1")
    origin = _recent_origin()
    root, research = _setup(tmp_path, origin, snap("2020-01-01T00:00:00Z", end="2026-01-02"))
    for asset in ("BTC", "ETH"):
        (root / "forecasts" / asset).mkdir(parents=True, exist_ok=True)
        src = next((root / "forecasts" / "BTC").glob("*.jsonl"))
        (root / "forecasts" / asset / src.name).write_text(src.read_text())
    for asset in ("BTC", "ETH", "BTC", "ETH"):
        assert mm.main(["x", str(root), str(research), asset]) == 0
    events = [json.loads(l) for f in (root / "events").glob("*.jsonl") for l in f.read_text().splitlines()]
    assert sorted(e["asset"] for e in events) == ["BTC", "ETH"]


@pytest.mark.parametrize("mutate", [
    lambda s: s.update(series="x"),
    lambda s: s["series"].append("not-an-object"),
    lambda s: s["series"].append({"source": "ECB"}),
    lambda s: s["series"].append({"source": "ECB", "tenor": "2Y"}),
    lambda s: s["series"].append({"source": "ECB", "tenor": "2Y", "observations": {}}),
    lambda s: s["series"].append({"source": "ECB", "tenor": "2Y", "observations": ["x"]}),
    lambda s: s["series"][0]["observations"].append(None),
    lambda s: s["series"][0].update(raw_response_sha256=5),
    lambda s: s["series"][0]["observations"][0].update(raw_response_sha256=[1]),
    lambda s: s["series"][0]["observations"][0].pop("observation_date"),
    lambda s: s["series"][0]["observations"][0].pop("value"),
])
def test_malformed_structure_returns_a_status_not_an_exception(mutate):
    s = snap("2026-12-19T00:30:00Z")
    mutate(s)
    assert mf.features([s], ORIGIN)["status"] == "SNAPSHOT_INVALID"


@pytest.mark.parametrize("doc", [None, [], "x", 5, {"schema": 1}])
def test_non_object_documents_are_invalid(doc):
    assert mf.features([doc], ORIGIN)["status"] == "SNAPSHOT_INVALID"


def test_malformed_jsonl_lines_fail_closed(tmp_path):
    raw = tmp_path / "raw"
    raw.mkdir()
    good = json.dumps(snap("2026-12-19T00:30:00Z"))
    (raw / "a.jsonl").write_bytes((good + "\n{not json\n\xff\xfe\n[1,2]\n").encode("latin-1"))
    docs = mf.read_snapshots(raw)
    assert len(docs) == 4
    assert mf.features(docs, ORIGIN)["status"] == "SNAPSHOT_INVALID"
    assert mf.features(docs[:1], ORIGIN)["status"] == "OK"


def test_schema_1_with_the_early_timestamp_is_rejected():
    s = snap("2026-12-19T00:30:00Z")
    s["schema"] = "cpx-macro-snapshot/1"
    assert mf.features([s], ORIGIN)["status"] == "SNAPSHOT_INVALID"


def test_no_prediction_events_are_marked_as_attempt_history(tmp_path, monkeypatch):
    monkeypatch.setenv("CPX_M1_ENABLED", "1")
    root, research = _setup(tmp_path, _recent_origin(), snap("2020-01-01T00:00:00Z", end="2026-01-02"))
    assert mm.main(["x", str(root), str(research)]) == 0
    events = [json.loads(l) for f in (root / "events").glob("*.jsonl") for l in f.read_text().splitlines()]
    assert [e["semantics"] for e in events] == ["attempt_history"]


def test_recovered_origin_keeps_the_attempt_event_and_ends_with_one_forecast(tmp_path, monkeypatch):
    monkeypatch.setenv("CPX_M1_ENABLED", "1")
    origin = _recent_origin()
    root, research = _setup(tmp_path, origin, snap("2020-01-01T00:00:00Z", end="2026-01-02"))
    assert mm.main(["x", str(root), str(research)]) == 0
    (research / "macro" / "raw" / "2026-12.jsonl").write_text(json.dumps(_fresh_snapshot()) + "\n")
    assert mm.main(["x", str(root), str(research)]) == 0
    events = [json.loads(l) for f in (root / "events").glob("*.jsonl") for l in f.read_text().splitlines()]
    forecasts = [json.loads(l) for f in (root / "forecasts" / "BTC").glob("*.jsonl")
                 for l in f.read_text().splitlines() if mm.MODEL in l]
    assert len(events) == 1 and events[0]["semantics"] == "attempt_history"
    assert len(forecasts) == 1


def test_no_repository_consumer_reads_events_as_a_final_disposition():
    """Consumers (report, verifier, dashboard) must not read events to decide an origin's outcome;
    if one starts to, it has to treat no_prediction as attempt history and this test must change."""
    root = Path(__file__).resolve().parents[1]
    consumers = [root / "site" / "index.html", root / "crates" / "cpx-ledger" / "src" / "report.rs",
                 root / "crates" / "cpx-ledger" / "src" / "report_main.rs",
                 root / "crates" / "cpx-ledger" / "src" / "verify_main.rs"]
    for path in consumers:
        text = path.read_text(encoding="utf-8")
        assert "no_prediction" not in text, path.name
        assert '"events"' not in text and "events/" not in text, path.name


GOLDEN = Path(__file__).resolve().parents[1] / "crates" / "cpx-ingest" / "tests" / "fixtures" / "macro_snapshot_v2_golden.json"


def test_producer_golden_document_is_invisible_before_completion_and_visible_after():
    """Cross-boundary contract: the serialised document the Rust producer emits (pinned by the Rust
    test `producer_output_matches_the_golden_schema_2_document`, synthetic values only) is fed to
    the feature builder. Fetch started 12:00:00Z; the producer stamped retrieved_at_utc 12:00:07Z."""
    doc = json.loads(GOLDEN.read_text(encoding="utf-8"))
    assert doc["schema"] == mf.SCHEMA
    assert doc["fetch_started_at_utc"] == "2026-12-19T12:00:00Z"
    assert doc["retrieved_at_utc"] == "2026-12-19T12:00:07Z"
    for origin in ("2026-12-19T12:00:00Z", "2026-12-19T12:00:06Z"):    # during the fetch / before completion
        f = mf.features([doc], ms(origin))
        assert f["status"] == "INSUFFICIENT_HISTORY" and f["n_obs"] == 0, origin
    at = mf.features([doc], ms("2026-12-19T12:00:07Z"))                  # the instant it was stamped
    assert at["status"] == "OK" and at["n_obs"] == 10
    assert at["latest_obs_date"] == "2026-12-18" and at["age_days"] == 1
    assert at["d10y_5d_pp"] == pytest.approx(0.10) and at["ecb_d10y_5d_pp"] == pytest.approx(0.05)
    assert at["ust_10y_sha256"] and len(at["ust_10y_sha256"]) == 64


def test_consumer_trusts_the_producer_stamp_so_the_rust_golden_test_must_pin_it():
    doc = json.loads(GOLDEN.read_text(encoding="utf-8"))
    doc["retrieved_at_utc"] = doc["fetch_started_at_utc"]          # what schema 1 did
    assert mf.features([doc], ms("2026-12-19T12:00:03Z"))["n_obs"] > 0   # would leak: the guard is the producer
    assert doc["retrieved_at_utc"] < "2026-12-19T12:00:07Z"
