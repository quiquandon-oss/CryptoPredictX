"""Is the market crowded? The hourly row, the steps and the card (owner decision 197)."""
import datetime as dt
import json

import pytest

from models import crowd
from models.challengers import HOUR_MS, iso

NOW = dt.datetime(2026, 12, 24, 15, 11, tzinfo=dt.timezone.utc)
T = int(NOW.timestamp() * 1000)
DAY = 24 * HOUR_MS


def provider(rate=lambda day: 0.00001 + day / 1e8, bets="50000", hours=720):
    """Like Hyperliquid: 500 rows at most in one answer, the oldest first."""
    rows = [{"coin": "BTC", "fundingRate": str(rate(i // 24)), "time": T - i * HOUR_MS - 60_000} for i in range(hours)][::-1]

    def get(body):
        if body["type"] == "metaAndAssetCtxs":
            return [{"universe": [{"name": "ETH"}, {"name": "BTC"}]}, [{"openInterest": "1"}, {"openInterest": bets}]]
        return [r for r in rows if r["time"] >= body["startTime"]][:500]
    return get


def test_the_newest_day_is_compared_with_the_days_before():
    mean, rank = crowd.funding(T, provider())                     # each older day was higher
    assert (round(mean, 10), rank) == (0.00001, 0)
    assert crowd.funding(T, provider(lambda d: 0.00002 if d == 0 else 0.00001))[1] == 100
    assert crowd.funding(T, provider(lambda d: 0.0000125))[1] == 0  # the same value is not "higher"
    with pytest.raises(ValueError):
        crowd.funding(T, provider(hours=300))


def test_old_funding_is_never_saved_as_the_funding_of_now(tmp_path):
    get = provider()

    def late(hours):
        return lambda body: [r for r in get(body) if r["time"] <= T - hours * HOUR_MS] if body["type"] == "fundingHistory" else get(body)
    with pytest.raises(ValueError, match="old"):                   # 21 of 24 hours are there, but the newest are missing
        crowd.store(tmp_path, NOW, late(3))
    assert not (tmp_path / "context/market").exists()
    assert crowd.store(tmp_path, NOW, late(1))                     # one late hour is normal


def test_one_row_an_hour_and_nothing_after_a_bad_answer(tmp_path):
    assert crowd.store(tmp_path, NOW, provider()) and not crowd.store(tmp_path, NOW + dt.timedelta(minutes=20), provider())
    file = tmp_path / "context/market/2026-12.jsonl"
    assert [json.loads(x)["open_bets_btc"] for x in file.read_text().splitlines()] == [50000]
    for bad in ("0", "nan", None):
        with pytest.raises((ValueError, TypeError)):
            crowd.store(tmp_path, NOW + dt.timedelta(hours=1), provider(bets=bad))
    assert len(file.read_text().splitlines()) == 1


@pytest.mark.parametrize("mean, rank, step", [(2e-5, 95, 2), (2e-5, 75, 1), (2e-5, 60, 0), (1e-5, 95, 0), (-1e-6, 5, -2), (-1e-6, 20, -1), (-1e-6, 50, 0), (1e-6, 0, 0)])
def test_the_cost_counts_only_when_it_is_rare_and_not_normal(mean, rank, step):
    assert crowd.cost_step(mean, rank) == step


def rows(root, *items):
    d = root / "context/market"
    d.mkdir(parents=True, exist_ok=True)
    d.joinpath("2026-12.jsonl").write_text("".join(json.dumps({"t": T - round(h * HOUR_MS), "open_bets_btc": b, "funding_day": 2e-5, "funding_rank_pct": 95}) + "\n" for h, b in items))


def test_the_card_needs_a_row_of_the_day_before(tmp_path):
    assert crowd.card(tmp_path, NOW) is None
    rows(tmp_path, (0, 110), (20, 100))
    c = crowd.card(tmp_path, NOW)
    assert (c["cost"], c["bets"], c["level"], c["calls_per_put"]) == (2, None, None, None)
    rows(tmp_path, (0, 110), (23.5, 100), (25, 50))
    c = crowd.card(tmp_path, NOW)
    assert c == {"at": iso(T), "cost": 2, "cost_rank_pct": 95, "bets_change_pct": 10.0, "bets": 2, "level": 4, "calls_per_put": None}
    rows(tmp_path, (0, 90), (24, 100))
    assert crowd.card(tmp_path, NOW)["bets"] == 0                # fewer open bets are not a crowd
    rows(tmp_path, (3, 100), (27, 100))
    assert crowd.card(tmp_path, NOW) is None                     # too old


def test_the_options_are_shown_only_when_they_are_new(tmp_path):
    rows(tmp_path, (0, 100), (24, 100))
    f = tmp_path / "context/options/2026-12.jsonl"
    f.parent.mkdir(parents=True)
    f.write_text(json.dumps({"t": T - 7 * HOUR_MS, "opt_oi_calls_btc": 9, "opt_oi_puts_btc": 3}) + "\n")
    assert crowd.card(tmp_path, NOW)["calls_per_put"] is None
    with f.open("a") as x:
        x.write(json.dumps({"t": T - HOUR_MS, "opt_oi_calls_btc": 13.1, "opt_oi_puts_btc": 10}) + "\n" + json.dumps({"t": T, "errors": {"a": "b"}}) + "\n")
    assert crowd.card(tmp_path, NOW)["calls_per_put"] == 1.31
