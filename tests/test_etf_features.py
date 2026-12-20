from datetime import datetime, timezone

from models.etf_features import days_digest, features


def ms(text):
    return int(datetime.fromisoformat(text).replace(tzinfo=timezone.utc).timestamp() * 1000)


def snap(first_seen, days, asset="btc"):
    s = {"asset_path": asset, "first_seen_utc": first_seen,
         "raw_response": {"days": [{"date": d, "netFlowUsdM": v} for d, v in days]}}
    s["days_sha256"] = days_digest(s)
    return s


# 2026-12-14 is a Monday.
DAYS = [("2026-12-11", 50.0), ("2026-12-12", 0), ("2026-12-13", 0), ("2026-12-14", -20.0),
        ("2026-12-15", 10.0), ("2026-12-16", 30.0), ("2026-12-17", 5.5), ("2026-12-18", 0)]


def test_weekend_and_unpublished_zeros_are_missing():
    f = features([snap("2026-12-18T23:10:00Z", DAYS)], "btc", ms("2026-12-19T00:00:00"))
    assert f["status"] == "OK"
    assert f["last_flow_date"] == "2026-12-17"
    assert f["flow_1d_usd_m"] == 5.5
    assert f["flow_3d_usd_m"] == 45.5
    assert f["flow_5d_usd_m"] == 75.5  # 50 -20 10 30 5.5, weekend skipped
    assert f["last_flow_age_days"] == 2


def test_snapshot_seen_after_origin_is_invisible():
    early = snap("2026-12-17T06:10:00Z", DAYS[:6])
    late = snap("2026-12-19T06:10:00Z", DAYS)
    f = features([early, late], "btc", ms("2026-12-18T12:00:00"))
    assert f["snapshot_first_seen_utc"] == "2026-12-17T06:10:00Z"
    assert f["last_flow_date"] == "2026-12-16"


def test_same_day_rows_are_never_used():
    f = features([snap("2026-12-17T23:10:00Z", DAYS[:7])], "btc", ms("2026-12-17T23:30:00"))
    assert f["last_flow_date"] == "2026-12-16"


def test_no_snapshot_or_short_history_gives_none():
    assert features([], "btc", ms("2026-12-19T00:00:00"))["status"] == "NO_DATA"
    f = features([snap("2026-12-16T06:00:00Z", DAYS[:4])], "btc", ms("2026-12-16T12:00:00"))
    assert f["flow_1d_usd_m"] == -20.0 and f["flow_5d_usd_m"] is None


def test_other_asset_is_ignored():
    f = features([snap("2026-12-18T23:10:00Z", DAYS, asset="eth")], "btc", ms("2026-12-19T00:00:00"))
    assert f["status"] == "NO_DATA"
