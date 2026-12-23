from models import coingecko_model as cg
from models.challengers import append, read_jsonl

ORIGIN = 1_797_746_400_000  # an hour boundary
NOW = ORIGIN + 7 * 60_000


def feature(collected, change=3.0, updated=None):
    return {"source": cg.FEATURE_SOURCE, "collected_at_ms": collected,
            "provider_updated_at_ms": updated or collected,
            "mcap_change_24h_pct": change, "observations_sha256": "a" * 64}


def ledger(tmp_path, *features):
    base = {"origin_ms": ORIGIN, "horizon": "24h", "model": cg.BASE_MODEL,
            "probs": [0.3, 0.3, 0.4], "n_bars": 96, "target_utc": "t",
            "k": 1.0, "sigma": 0.01, "band": 0.01, "n_train": 100}
    append(tmp_path / "forecasts" / "BTC" / "2026-12.jsonl", [base])
    if features:
        append(tmp_path / "features" / "coingecko" / "2026-12.jsonl", list(features))
    return tmp_path


def g1(root):
    return [f for f in read_jsonl(root / "forecasts" / "BTC") if f["model"] == cg.MODEL]


def test_tilt_keeps_neutral_and_direction():
    up, down, neutral = cg.tilt([0.3, 0.3, 0.4], 3.0)
    assert up > 0.3 > down and neutral == 0.4 and abs(up + down + neutral - 1) < 1e-6
    up, down, _ = cg.tilt([0.3, 0.3, 0.4], -3.0)
    assert up < 0.3 < down


def test_uses_only_values_known_at_the_origin(tmp_path):
    root = ledger(tmp_path, feature(ORIGIN - 1_800_000, change=-3.0),
                  feature(ORIGIN + 60_000, change=3.0),
                  feature(ORIGIN - 60_000, change=3.0, updated=ORIGIN + 1))
    cg.run(root, "BTC", NOW)
    [row] = g1(root)
    assert row["probs"][0] < 0.3
    assert row["cg_feature_ref"].endswith(str(ORIGIN - 1_800_000))


def test_stale_or_missing_gives_one_no_prediction_event(tmp_path):
    root = ledger(tmp_path, feature(ORIGIN - cg.MAX_AGE_MS - 1))
    cg.run(root, "BTC", NOW)
    cg.run(root, "BTC", NOW)
    assert g1(root) == []
    events = read_jsonl(root / "events")
    assert len(events) == 1 and events[0]["models"] == [cg.MODEL]


def test_second_run_adds_nothing_and_late_origin_is_skipped(tmp_path):
    root = ledger(tmp_path, feature(ORIGIN - 60_000))
    assert "skipped" in cg.run(root, "BTC", ORIGIN + 46 * 60_000)
    cg.run(root, "BTC", NOW)
    cg.run(root, "BTC", NOW)
    assert len(g1(root)) == 1
