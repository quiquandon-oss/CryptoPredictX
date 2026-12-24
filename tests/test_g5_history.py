"""G5 history test: no future data, live label rules, and a pass rule that luck does not pass. Invented prices only."""
import datetime as dt
import math

import numpy as np
import pytest

from models import g5_history as g

START = dt.datetime(2018, 1, 1, tzinfo=dt.timezone.utc)
YEARS = 3


def prices(years=YEARS, seed=1):
    """Random prices with changing volatility and no direction."""
    rng, n = np.random.default_rng(seed), years * 365 * g.DAY
    slow = np.repeat(np.cumsum(rng.normal(0, .15, n // g.DAY + 1)), g.DAY)[:n]
    slow -= np.linspace(slow[0], slow[-1], n)
    return 10_000 * np.exp(np.cumsum(rng.normal(0, .002, n) * np.exp(np.clip(slow, -1, 1))))


@pytest.fixture(scope="module")
def close():
    return prices()


@pytest.fixture(scope="module")
def hist(close):
    return g.History(close, START)


def all_forecasts(h):
    return {**{b: g.baseline(h, b) for b in g.BASELINES}, "M1": g.m1(h, 10.0)}


def test_the_sealed_period_is_closed(tmp_path):
    with pytest.raises(PermissionError):
        g.load(tmp_path / "a", tmp_path / "b", START, g.SEALED_START + dt.timedelta(days=1))


def test_a_bar_needs_both_exchanges(tmp_path):
    t = [g.ms(START) + i * g.BAR for i in range(8)]
    # both agree | too far apart | first missing | second missing | second without a trade | both agree | off the grid | -
    (tmp_path / "a").write_text("".join(f"{t[i]},100\n" for i in (0, 1, 3, 4, 5)) + f"{t[6] + 1},100\n")
    (tmp_path / "b").write_text(f"{t[0]},101,5\n{t[1]},103,5\n{t[2]},100,5\n{t[4]},100,0\n{t[5]},100,1\n{t[6]},100,5\n")
    c, share = g.load(tmp_path / "a", tmp_path / "b", START, START + dt.timedelta(hours=2))
    assert np.flatnonzero(~np.isnan(c)).tolist() == [0, 5] and share == 0.75


def test_no_forecast_uses_the_future(close, hist):
    """Prices after a moment change; every forecast up to that moment stays the same."""
    for cut in (int(2.5 * 365 * g.DAY), 2 * 365 * g.DAY + 7 * g.DAY):
        other = close.copy()
        other[cut + 1:] = prices(seed=9)[cut + 1:] * 3
        h2 = g.History(other, START)
        before = hist.origins <= cut
        assert before.sum() > 1000 and (~before).sum() > 100
        for (name, a), b in zip(all_forecasts(hist).items(), all_forecasts(h2).values()):
            assert np.array_equal(a[before], b[before], equal_nan=True), name
            assert not np.array_equal(a[~before], b[~before], equal_nan=True) or name == "B0", name


def test_forecasts_are_chances(hist):
    for name, p in all_forecasts(hist).items():
        ok = ~np.isnan(p).any(1)
        assert ok.sum() > 2000 and np.allclose(p[ok].sum(1), 1) and (p[ok] > 0).all(), name


def test_labels_follow_the_live_rule(hist):
    j = 2000
    i = hist.origins[j]
    r = math.log(hist.close[i + 96] / hist.close[i])
    sd = np.diff(np.log(hist.close[i - 96:i + 1])).std(ddof=1)
    assert hist.vol[1][i] == pytest.approx(sd, rel=1e-6)
    assert hist.band[j] == pytest.approx(hist.k[j] * sd * math.sqrt(96), rel=1e-6)
    assert hist.label[j] == (g.UP if r > hist.band[j] else g.DOWN if r < -hist.band[j] else g.NEUTRAL)


def test_a_gap_gives_no_forecast_and_no_outcome(close):
    c, i = close.copy(), 400 * g.DAY + 23
    c[i + 10] = np.nan
    h = g.History(c, START)
    j = {int(o): n for n, o in enumerate(h.origins)}
    first_after = min(o for o in j if o >= i + 10)
    assert np.isnan(h.band[j[first_after]])
    exact = close.copy()
    target = int(h.origins[1700]) + 96
    exact[target] = np.nan
    assert g.History(exact, START).label[1700] == -1


def test_logistic_finds_known_weights():
    rng = np.random.default_rng(3)
    x = rng.normal(size=(20_000, 2))
    q = 1 / (1 + np.exp(-(0.5 + x[:, 0])))
    p = g.Logistic(1e-3, 2).fit(x, (rng.random(20_000) < q).astype(int)).predict(x)[:, 1]
    assert np.abs(p - q).mean() < 0.02


def test_bootstrap_sign_blocks_and_missing_origins():
    rng = np.random.default_rng(5)
    noise = rng.normal(0, 1, 4000)
    assert g.bootstrap(noise + 0.3)[2] < 0.001 and g.bootstrap(noise - 0.3)[2] > 0.999
    gaps = (noise + 0.3).copy()
    gaps[rng.random(4000) < 0.2] = np.nan
    mean, _, p = g.bootstrap(gaps)
    assert mean == pytest.approx(np.nanmean(gaps)) and p < 0.001
    assert g.bootstrap(noise)[:3] == g.bootstrap(noise)[:3]
    assert g.bootstrap(np.full(4000, np.nan))[2] == 1.0
    slow = np.repeat(rng.normal(0, 1, 100), 40)       # neighbours are equal: blocks must give the wider error
    assert g.bootstrap(slow)[1] > 4 * g.bootstrap(slow, block=1)[1]


def test_luck_passes_the_bootstrap_at_most_about_5_percent():
    """Gains without any real advantage, with the overlap of 24-hour outcomes."""
    rng, hits, runs = np.random.default_rng(11), 0, 400
    for i in range(runs):
        e = rng.normal(size=4 * 365 * 3 + 3)
        hits += g.bootstrap(e[3:] + e[2:-1] + e[1:-2] + e[:-3], draws=500, seed=i)[2] <= 0.05
    assert hits / runs <= 0.085


def test_holm():
    assert g.holm([0.01, 0.04, 0.03]) == pytest.approx([0.03, 0.06, 0.06])
    assert g.holm([0.5, 1.0, 1.0]) == [1.0, 1.0, 1.0]


def test_calibration():
    rng = np.random.default_rng(2)
    p = rng.dirichlet([4, 4, 4], 50_000)
    y = (p.cumsum(1) > rng.random((50_000, 1))).argmax(1)
    assert max(g.calibration(p, y)) < 0.01
    wrong = np.column_stack([p[:, 0] + .1, p[:, 1], p[:, 2] - .1])
    assert g.calibration(wrong, y)[0] > 0.09


def world(edge, seed=4, n=4 * 365 * 3):
    """Outcomes with a true chance that moves; the candidate knows a part `edge` of it, the baseline does not."""
    rng = np.random.default_rng(seed)
    s = np.clip(rng.normal(0, .1, n), -.3, .3)
    true = np.column_stack([1 / 3 + s, 1 / 3 - s, np.full(n, 1 / 3)])
    y = (true.cumsum(1) > rng.random((n, 1))).argmax(1)
    flat = np.full((n, 3), 1 / 3)
    b = {"B0": g._onehot(np.full(n, g.NEUTRAL)), "B1": flat}
    grid, part = {"M1": np.ones(n, bool)}, {"M1": np.arange(n) * 3 // n}
    return g.judge({"M1": flat + edge * (true - flat), "M2": None, "M3": None}, b, "B1", y, part, grid)["M1"], y


def test_the_pass_rule_passes_a_real_advantage_and_rejects_the_rest():
    good, _ = world(1.0)
    assert good["pass"] and good["pass_direction"] and good["p_holm"] == pytest.approx(3 * good["p"])
    small, _ = world(0.02)
    assert not small["rules"]["size"] and not small["pass"]
    wrong, _ = world(-1.0)
    assert not wrong["pass"] and wrong["gain"] < 0 and not wrong["rules"]["every_baseline"]


def test_prices_without_a_pattern_give_no_pass(hist):
    f = all_forecasts(hist)
    n = len(hist.origins)
    t = hist.ends[hist.origins]
    used = {"M1": t >= g.ms(dt.datetime(2019, 1, 1, tzinfo=dt.timezone.utc))}
    r = g.judge({"M1": f.pop("M1"), "M2": None, "M3": None}, f, "B1", hist.label, {"M1": np.arange(n) * 3 // n}, used)["M1"]
    assert r["scored"] and not r["pass"] and not r["pass_direction"]
