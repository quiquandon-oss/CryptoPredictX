"""Rules and one-time test of the 3-month trend. Made-up numbers, standard library only."""
import datetime as dt
import importlib.util
import math
import random
import subprocess
import sys
from pathlib import Path

import pytest

FILE = Path(__file__).resolve().parents[1] / "research" / "trend_3m.py"
spec = importlib.util.spec_from_file_location("trend_3m", FILE)
t3 = importlib.util.module_from_spec(spec)
spec.loader.exec_module(t3)
DAY0 = dt.date(2015, 1, 1).toordinal()


def walk(seed, n=1500, start=DAY0 - 500, step=0.01):
    rng, x, out = random.Random(seed), 5.0, {}
    for d in range(start, start + n):
        x += rng.gauss(0, step)
        out[d] = math.exp(x)
    return out


def world():
    return {k: walk(i) for i, k in enumerate(("btc", "eurusd", "y2", "gpr", "usdt"))}


def test_weights_add_up_and_directions_are_as_approved():
    assert sum(w for w, _, _ in t3.SOURCES.values()) == pytest.approx(1)
    assert {k: (w, s) for k, (w, s, _) in t3.SOURCES.items()} == {
        "dollar": (0.30, -1), "rate2y": (0.20, -1), "tension": (0.20, -1), "usdt": (0.15, 1), "btc": (0.15, 1)}


def test_a_later_value_never_changes_an_earlier_score():
    data, day = world(), DAY0 + 300
    before = t3.scores(t3.pushes(data), DAY0, day)
    changed = {k: {d: v * (3 if d > day - t3.SOURCES[s][2] else 1) for d, v in data[k].items()}
               for k, s in (("btc", "btc"), ("eurusd", "dollar"), ("y2", "rate2y"), ("gpr", "tension"), ("usdt", "usdt"))}
    assert len(before) > 250 and t3.scores(t3.pushes(changed), DAY0, day) == before


def test_a_strong_dollar_pushes_bitcoin_down():
    eur = {d: 1.2 + 0.001 * math.sin(d) for d in range(DAY0, DAY0 + 400)}
    eur.update({d: 1.0 for d in range(DAY0 + 390, DAY0 + 400)})         # one euro buys fewer dollars
    data = {**world(), "eurusd": eur}
    assert t3.pushes(data)["dollar"][DAY0 + 399] == -1


@pytest.mark.parametrize("score,want", [(0.15, 1), (0.149, 0), (0, 0), (-0.3, 0), (-0.449, 0), (-0.45, -1), (-1, -1)])
def test_limits_of_the_call(score, want):
    assert t3.call(score) == want


def test_a_missing_source_gives_no_score_and_a_weekend_keeps_the_last_value():
    push = {k: {DAY0: 1} for k in t3.SOURCES}
    assert set(t3.scores(push, DAY0, DAY0 + 10)) == set(range(DAY0, DAY0 + 6))
    del push["usdt"][DAY0]
    assert t3.scores(push, DAY0, DAY0 + 10) == {}


def test_results_after_the_period_are_not_used():
    btc = walk(3)
    up = t3.outcomes(btc, DAY0, DAY0 + 200)
    assert max(up) == DAY0 + 200 - t3.HORIZON


def test_luck_counts_a_rising_market():
    right, luck = t3.edge([(1, True)] * 80 + [(1, False)] * 20)
    assert right == pytest.approx(luck) == 0.8                          # always "up" in a rising market is no skill


def judged(link, seed):
    """Blocks of 60 days with one direction. `link`: chance that the signal knows it."""
    rng, score, up = random.Random(seed), {}, {}
    for b in range(18):
        real = rng.random() < 0.5
        said = real if rng.random() < link else rng.random() < 0.5
        for d in range(b * 60, b * 60 + 60):
            up[DAY0 + d], score[DAY0 + d] = real, 0.5 if said else -0.5
    return t3.judge(score, up)["agrees"]


def test_a_real_link_agrees_and_no_link_seldom_does():
    assert sum(judged(1.0, s) for s in range(8)) == 8
    assert sum(judged(0.0, s) for s in range(20)) <= 6


def files(folder, last):
    for k, v in world().items():
        v = {**v, last.toordinal(): 1.0}
        (folder / f"{k}.csv").write_text("".join(f"{dt.date.fromordinal(d)},{x}\n" for d, x in sorted(v.items())))
    return folder


@pytest.mark.parametrize("last,args", [(dt.date(2024, 1, 1), ["development"]), (dt.date(2023, 12, 31), ["final"])])
def test_the_sealed_period_cannot_be_opened_by_accident(tmp_path, last, args):
    r = subprocess.run([sys.executable, str(FILE), str(files(tmp_path, last)), *args], capture_output=True, text=True)
    assert r.returncode != 0 and "agrees" not in r.stdout


def test_development_runs(tmp_path):
    r = subprocess.run([sys.executable, str(FILE), str(files(tmp_path, dt.date(2023, 12, 31))), "development"], capture_output=True, text=True)
    assert r.returncode == 0 and "agrees" in r.stdout


def test_the_final_test_runs_only_once(tmp_path, monkeypatch, capsys):
    folder = files(tmp_path, dt.date(2024, 1, 1))
    monkeypatch.setattr(t3, "RESULT", tmp_path / "result.json")
    args = ["x", str(folder), "final", "--open-sealed"]
    assert t3.main(args) == 0
    first = (tmp_path / "result.json").read_text()
    assert '"agrees": false' in first and '"script_sha256"' in first
    with pytest.raises(SystemExit, match="ran already"):
        t3.main(args)
    assert (tmp_path / "result.json").read_text() == first


def test_overlapping_days_do_not_count_as_separate_cases():
    days = list(range(DAY0, DAY0 + 900))
    got = t3.separate(days, [1] * 900, [True] * 900, 0.5)
    assert got == {"calls": [10, 10, 10], "right_calls": [10, 10, 10], "right_share": [1, 1, 1], "starts_better_than_luck": 1}   # 900 days, but only 10 separate cases


def test_right_calls_are_a_number_and_right_share_is_a_share():
    days = list(range(900))
    got = t3.separate(days, [1] * 900, [d < 360 for d in days], 0.5)   # each first day: 10 separate calls, the first 4 are right
    assert (got["calls"], got["right_calls"], got["right_share"]) == ([10] * 3, [4] * 3, [0.4] * 3)


def test_the_result_depends_on_the_separate_cases(monkeypatch):
    score, up = {}, {}
    for d in range(1080):
        up[DAY0 + d] = (d // 60 * 7919) % 5 < 2
        score[DAY0 + d] = 0.5 if up[DAY0 + d] else -0.5
    assert t3.judge(score, up)["agrees"]
    monkeypatch.setattr(t3, "separate", lambda *a: {"starts_better_than_luck": 0.79})
    assert not t3.judge(score, up)["agrees"]
