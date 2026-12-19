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
    snap = {"asset_path": "btc", "first_seen_utc": seen, "days_sha256": "d" * 64,
            "raw_response": {"days": [{"date": d, "netFlowUsdM": v} for d, v in days]}}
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
