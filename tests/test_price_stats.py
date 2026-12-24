"""Q1, the short-term price model. Made-up prices, standard library only."""
import json
import math
import random
from pathlib import Path

import pytest
import yaml

from models import price_stats as ps
from models.challengers import INTERVAL_MS, iso, read_jsonl

ROOT = Path(__file__).resolve().parents[1]
ORIGIN = 1_798_099_200_000 // ps.HOUR_MS * ps.HOUR_MS
SETTINGS = json.loads(ps.SETTINGS.read_text())


def prices(end=ORIGIN, days=31, seed=1):
    rng, p, out = random.Random(seed), 11.0, {}
    for i in range(days * 96, -1, -1):
        p += rng.gauss(0, 0.002)
        out[end - i * INTERVAL_MS] = math.exp(p)
    return out


def ledger(root, bars, origin=ORIGIN):
    folder = root / "candles" / ps.SOURCE / "BTC" / "15m"
    folder.mkdir(parents=True)
    (folder / "x.csv").write_text("open_time_ms,close\n" + "".join(f"{t - INTERVAL_MS},{c!r}\n" for t, c in sorted(bars.items())))
    base = [{"origin_ms": origin, "horizon": h, "model": "B1-class-prior", "probs": [0.3, 0.3, 0.4], "k": 0.4, "sigma": 0.002,
             "band": 0.002, "n_train": 700, "n_bars": 4 * n, "target_utc": iso(origin + n * ps.HOUR_MS)} for h, n in ps.HOURS.items()]
    ps.append(root / "forecasts" / "BTC" / "2026-12.jsonl", base)
    return root


def run(root, late=12 * 60_000, asset="BTC"):
    assert ps.main(["x", str(root), asset], clock=lambda: ORIGIN + late) == 0
    return [f for f in read_jsonl(root / "forecasts" / "BTC") if f["model"] == ps.MODEL]


def test_one_forecast_per_time_range_and_a_second_run_adds_nothing(tmp_path):
    rows = run(ledger(tmp_path, prices()))
    assert sorted(r["horizon"] for r in rows) == ["1h", "24h", "4h"]
    for r in rows:
        assert sum(r["probs"]) == pytest.approx(1, abs=1e-5) and min(r["probs"]) >= 0.0099
        assert r["experimental"] is True and r["model_version"] == SETTINGS["version"]
        assert (r["band"], r["target_utc"]) == (0.002, iso(ORIGIN + ps.HOURS[r["horizon"]] * ps.HOUR_MS))
    assert run(tmp_path) == rows


def test_a_later_price_changes_nothing():
    bars = prices()
    x = ps.inputs(bars, ORIGIN, 0.4, 0.002)
    assert ps.inputs({**bars, **{ORIGIN + i * INTERVAL_MS: 1.0 for i in range(1, 97)}}, ORIGIN, 0.4, 0.002) == x


@pytest.mark.parametrize("late", [46 * 60_000, -60_000])
def test_no_forecast_after_45_minutes_or_before_the_origin(tmp_path, late):
    assert run(ledger(tmp_path, prices()), late) == []


def test_a_missing_price_gives_one_event_and_no_forecast(tmp_path):
    bars = prices(days=10)
    ledger(tmp_path, bars)
    assert run(tmp_path) == [] and run(tmp_path) == []
    events = read_jsonl(tmp_path / "events")
    assert len(events) == 1 and events[0]["models"] == [ps.MODEL] and events[0]["type"] == "no_prediction"


def test_few_gaps_are_accepted_and_many_are_not():
    bars = prices()
    for i in range(20, 24):
        del bars[ORIGIN - i * 5 * INTERVAL_MS - INTERVAL_MS]
    assert len(ps.inputs(bars, ORIGIN, 0.4, 0.002)) == 21
    for i in range(1, 6):
        bars.pop(ORIGIN - i * INTERVAL_MS, None)
    with pytest.raises(ValueError):
        ps.inputs(bars, ORIGIN, 0.4, 0.002)


def test_other_coins_get_nothing(tmp_path):
    root = ledger(tmp_path, prices())
    assert run(root, asset="ETH") == [] and not (root / "forecasts" / "ETH").exists()


def test_the_frozen_settings_are_complete_and_stop_before_2024():
    assert SETTINGS["learned_on"].endswith("2017-01-01 to 2023-12-31")
    assert {h: p["kind"] for h, p in SETTINGS["horizons"].items()} == {"1h": "trees", "4h": "trees", "24h": "logistic"}
    assert len(SETTINGS["horizons"]["24h"]["mean"]) == 13
    for h in ("1h", "4h"):
        for trees in SETTINGS["horizons"][h]["trees"]:
            assert len(trees) == 120
            for tree in trees:
                for i, node in enumerate(tree):
                    assert len(node) == 1 or (0 <= node[0] < 21 and i < node[2] < len(tree) and i < node[3] < len(tree))


def test_known_answers_of_the_trained_model():
    """Made with scikit-learn during the training; the plain Python version must give the same."""
    x = [0.1, 0.05, -0.2, -0.3, -0.4, -0.9, 0.5, 0.8660254, 0.8660254, 0.5, 0, 0, 0, 1.2, 0.8, -0.5, 0.3, 1.0, -0.7, 0.2, 0.4]
    for h, p in KNOWN.items():
        assert ps.predict(SETTINGS["horizons"][h], x) == pytest.approx(p, abs=1e-6)


def test_the_step_never_blocks_the_run():
    steps = yaml.safe_load((ROOT / ".github/workflows/collect.yml").read_text())["jobs"]["collect"]["steps"]
    step = next(s for s in steps if "models.price_stats" in s.get("run", ""))
    assert step["continue-on-error"] is True


@pytest.mark.parametrize("probs", [[0.37, 0.34, 0.29], [0.6, 0.1, 0.3], [0.01, 0.98, 0.01], [1 / 3, 1 / 3, 1 / 3]])
def test_the_price_range_has_exactly_the_chances_of_the_model(probs):
    q, band = ps.quantiles(probs, 0.01), 0.01
    assert q == sorted(q) and len(q) == 9
    n = ps.NormalDist(q[4], (q[8] - q[4]) / ps.NormalDist().inv_cdf(0.9))
    assert [1 - n.cdf(band), n.cdf(-band)] == pytest.approx(probs[:2], abs=1e-9)


KNOWN = {'1h': [0.26965098, 0.3014299, 0.42891912], '4h': [0.31200109, 0.27024022, 0.41775869], '24h': [0.32190198, 0.27244107, 0.40565695]}
