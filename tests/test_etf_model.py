import json
import time

from models import etf_model
from models.etf_model import tilt


def test_tilt_moves_between_up_and_down_only():
    base = [0.32, 0.34, 0.34]
    up = tilt(base, 1000.0)
    assert up[0] > base[0] and up[1] < base[1] and up[2] == base[2]
    assert abs(sum(up) - 1) < 1e-9
    down = tilt(base, -1000.0)
    assert down[0] < base[0] and down[1] > base[1]
    assert tilt(base, 0.0) == base
    assert tilt([0.98, 0.01, 0.01], 1e9)[1] >= 0.01 - 1e-9


def _ledger(tmp_path, origin):
    fc = tmp_path / "ledger" / "forecasts" / "BTC"
    fc.mkdir(parents=True)
    row = {"origin_ms": origin, "horizon": "24h", "model": "B1-class-prior",
           "probs": [0.32, 0.34, 0.34], "n_bars": 96, "target_utc": "x", "k": 1.0,
           "sigma": 0.01, "band": 0.001, "n_train": 100}
    (fc / f"{time.strftime('%Y-%m', time.gmtime(origin / 1000))}.jsonl").write_text(json.dumps(row) + "\n")
    raw = tmp_path / "research" / "etf" / "raw"
    raw.mkdir(parents=True)
    from datetime import datetime, timedelta, timezone
    o = datetime.fromtimestamp(origin / 1000, tz=timezone.utc)
    days = [((o - timedelta(days=n)).date().isoformat(), 100.0 * n) for n in (5, 4, 3, 2, 1)]
    seen = (o - timedelta(hours=1)).strftime("%Y-%m-%dT%H:%M:%SZ")
    snap = {"asset_path": "btc", "first_seen_utc": seen,
            "raw_response": {"days": [{"date": d, "netFlowUsdM": v} for d, v in days]}}
    from models.etf_features import days_digest
    snap["days_sha256"] = days_digest(snap)
    (raw / "2026-01.jsonl").write_text(json.dumps(snap) + "\n")
    return tmp_path / "ledger", tmp_path / "research"


def test_main_is_idempotent_and_never_writes_raw_rows(tmp_path, monkeypatch):
    origin = (int(time.time()) // 900) * 900 * 1000
    root, research = _ledger(tmp_path, origin)
    for _ in range(2):
        assert etf_model.main(["x", str(root), str(research)]) == 0
    rows = [json.loads(l) for f in (root / "forecasts" / "BTC").glob("*.jsonl") for l in f.read_text().splitlines()]
    assert sum(r["model"] == "E1-etf-flow" for r in rows) == 1
    feats = list((root / "features" / "etf" / "BTC").glob("*.jsonl"))
    text = "".join(f.read_text() for f in feats)
    assert text.count("\n") == 1
    assert "raw_response" not in text and "netFlowUsdM" not in text


def _forecasts(root):
    return [json.loads(l) for f in (root / "forecasts" / "BTC").glob("*.jsonl")
            for l in f.read_text().splitlines()]


def test_partial_write_is_finished_from_the_stored_feature_row(tmp_path, monkeypatch):
    origin = (int(time.time()) // 900) * 900 * 1000
    root, research = _ledger(tmp_path, origin)
    real_append = etf_model.append
    calls = {"n": 0}

    def crash_on_forecast(path, rows):
        if "forecasts" in str(path):
            raise RuntimeError("runner killed")
        real_append(path, rows)

    monkeypatch.setattr(etf_model, "append", crash_on_forecast)
    try:
        etf_model.main(["x", str(root), str(research)])
    except RuntimeError:
        calls["n"] += 1
    assert calls["n"] == 1 and not any(r["model"] == "E1-etf-flow" for r in _forecasts(root))
    monkeypatch.setattr(etf_model, "append", real_append)
    # The private store changes before the retry: the stored row must be used.
    for f in (research / "etf" / "raw").glob("*.jsonl"):
        f.write_text("")
    assert etf_model.main(["x", str(root), str(research)]) == 0
    e1 = [r for r in _forecasts(root) if r["model"] == "E1-etf-flow"]
    assert len(e1) == 1
    feats = "".join(f.read_text() for f in (root / "features" / "etf" / "BTC").glob("*.jsonl"))
    assert feats.count("\n") == 1


def test_checksum_mismatch_gives_no_prediction(tmp_path):
    origin = (int(time.time()) // 900) * 900 * 1000
    root, research = _ledger(tmp_path, origin)
    raw = next((research / "etf" / "raw").glob("*.jsonl"))
    snap = json.loads(raw.read_text())
    snap["days_sha256"] = "0" * 64
    raw.write_text(json.dumps(snap) + "\n")
    etf_model.main(["x", str(root), str(research)])
    assert not any(r["model"] == "E1-etf-flow" for r in _forecasts(root))
    events = "".join(f.read_text() for f in (root / "events").glob("*.jsonl"))
    assert "checksum mismatch" in events


def test_step_failure_records_one_event(tmp_path):
    origin = (int(time.time()) // 900) * 900 * 1000
    root, _ = _ledger(tmp_path, origin)
    for _ in range(2):
        etf_model.main(["x", "--step-failed", str(root), "BTC", "private ETF store checkout failed"])
    events = [json.loads(l) for f in (root / "events").glob("*.jsonl") for l in f.read_text().splitlines()]
    assert len(events) == 1 and events[0]["models"] == ["E1-etf-flow"]


def _events(root):
    return [json.loads(l) for f in (root / "events").glob("*.jsonl")
            for l in f.read_text().splitlines()] if (root / "events").exists() else []


def _set_checksum(research, value):
    raw = next((research / "etf" / "raw").glob("*.jsonl"))
    snap = json.loads(raw.read_text())
    if value is None:
        snap.pop("days_sha256", None)
    else:
        snap["days_sha256"] = value
    raw.write_text(json.dumps(snap) + "\n")


def test_missing_or_malformed_checksum_gives_no_prediction(tmp_path):
    cases = {None: "checksum missing", "abc": "checksum malformed",
             "A" * 64: "checksum malformed", "g" * 64: "checksum malformed",
             12345: "checksum malformed"}
    for i, (value, reason) in enumerate(cases.items()):
        origin = (int(time.time()) // 900) * 900 * 1000
        root, research = _ledger(tmp_path / str(i), origin)
        _set_checksum(research, value)
        assert etf_model.main(["x", str(root), str(research)]) == 0
        assert not any(r["model"] == "E1-etf-flow" for r in _forecasts(root)), value
        ev = _events(root)
        assert len(ev) == 1 and reason in ev[0]["reason"], (value, ev)
        feats = "".join(f.read_text() for f in (root / "features" / "etf" / "BTC").glob("*.jsonl"))
        assert json.loads(feats)["flow_3d_usd_m"] is None


def test_interrupted_no_prediction_event_is_written_on_retry_exactly_once(tmp_path, monkeypatch):
    origin = (int(time.time()) // 900) * 900 * 1000
    root, research = _ledger(tmp_path, origin)
    _set_checksum(research, None)
    real_append = etf_model.append

    def crash_on_event(path, rows):
        if "events" in str(path):
            raise RuntimeError("runner killed")
        real_append(path, rows)

    monkeypatch.setattr(etf_model, "append", crash_on_event)
    try:
        etf_model.main(["x", str(root), str(research)])
        raise AssertionError("expected the simulated crash")
    except RuntimeError:
        pass
    assert _events(root) == []
    assert (root / "features" / "etf" / "BTC").exists()  # feature row was appended
    monkeypatch.setattr(etf_model, "append", real_append)
    for _ in range(2):
        assert etf_model.main(["x", str(root), str(research)]) == 0
    ev = _events(root)
    assert len(ev) == 1 and "checksum missing" in ev[0]["reason"]
    feats = "".join(f.read_text() for f in (root / "features" / "etf" / "BTC").glob("*.jsonl"))
    assert feats.count("\n") == 1
    assert not any(r["model"] == "E1-etf-flow" for r in _forecasts(root))


def _edit_snapshot(research, fn):
    raw = next((research / "etf" / "raw").glob("*.jsonl"))
    snap = json.loads(raw.read_text())
    fn(snap)
    from models.etf_features import days_digest
    snap["days_sha256"] = days_digest(snap)
    raw.write_text(json.dumps(snap) + "\n")


SECRETISH = "2099-99-99T99"


def test_malformed_first_seen_or_daily_row_gives_one_no_prediction(tmp_path):
    cases = {
        "first_seen garbage": (lambda s: s.__setitem__("first_seen_utc", SECRETISH),
                               "malformed timestamp"),
        "first_seen naive": (lambda s: s.__setitem__("first_seen_utc", "2026-01-01T00:00:00"),
                             "without timezone"),
        "first_seen missing": (lambda s: s.pop("first_seen_utc"), "not text"),
        "daily date garbage": (lambda s: s["raw_response"]["days"][0].__setitem__("date", SECRETISH),
                               "malformed daily date"),
        "daily date missing": (lambda s: s["raw_response"]["days"][0].pop("date"),
                               "malformed daily date"),
        "daily flow text": (lambda s: s["raw_response"]["days"][0].__setitem__("netFlowUsdM", "12"),
                            "malformed daily flow"),
    }
    for i, (name, (edit, reason)) in enumerate(cases.items()):
        origin = (int(time.time()) // 900) * 900 * 1000
        root, research = _ledger(tmp_path / str(i), origin)
        _edit_snapshot(research, edit)
        for _ in range(2):  # a re-run adds nothing
            assert etf_model.main(["x", str(root), str(research)]) == 0, name
        assert not any(r["model"] == "E1-etf-flow" for r in _forecasts(root)), name
        ev = _events(root)
        assert len(ev) == 1 and reason in ev[0]["reason"], (name, ev)
        public = "".join(f.read_text() for d in ("events", "features") for f in (root / d).rglob("*.jsonl"))
        assert SECRETISH not in public and "netFlowUsdM" not in public, name


def test_public_rows_never_give_the_exact_flow_away(tmp_path):
    """The invented store has 300, 200 and 100 on the last three days: the exact 3-day flow is 600."""
    from models.etf_features import public_features
    from scripts.ledger_integrity import _check_etf_feature_rows
    origin = (int(time.time()) // 900) * 900 * 1000
    root, research = _ledger(tmp_path, origin)
    assert etf_model.main(["x", str(root), str(research)]) == 0
    text = "".join(f.read_text() for f in (root / "features" / "etf" / "BTC").glob("*.jsonl"))
    row = json.loads(text)
    _check_etf_feature_rows(text.encode(), "features/etf/BTC/x.jsonl")
    assert (row["feature_set"], row["flow_3d_usd_m"], row["flow_step_usd_m"]) == ("etf-flow-v2", 500, 250)
    assert "flow_1d_usd_m" not in row and "flow_5d_usd_m" not in row
    e1 = next(r for r in _forecasts(root) if r["model"] == "E1-etf-flow")
    assert e1["probs"] == tilt([0.32, 0.34, 0.34], 500) and e1["probs"] != tilt([0.32, 0.34, 0.34], 600)
    assert e1["model_params"]["flow_step_usd_m"] == 250 and e1["etf_feature_set"] == "etf-flow-v2"
    # Every flow inside one step gives the same public row.
    rows = [public_features({"flow_1d_usd_m": f, "flow_3d_usd_m": f, "flow_5d_usd_m": f}) for f in (-124.9, 0.0, 0.1, 124.9)]
    assert all(r == rows[0] and str(r["flow_3d_usd_m"]) == "0" for r in rows)
