"""The 3-month trend for the app: the frozen rules, once a day, without raw values and without a look at a later day."""
import datetime as dt
import json
import subprocess
from pathlib import Path

import pytest
import yaml

from models import trend_card as tc
from research import trend_3m as rules

UTC = dt.timezone.utc
LAST = dt.date(2026, 12, 23)
NOW = dt.datetime(2026, 12, 24, 5, tzinfo=UTC)
DAYS = [LAST - dt.timedelta(days=i) for i in range(tc.HISTORY + 1)]


def series(jump: float = 0.0, days=DAYS) -> dict[int, float]:
    """A small wave, with an optional strong move in the last 20 days."""
    return {d.toordinal(): 100 * (1 + 0.01 * (d.toordinal() % 7) / 7) * (1 + jump if (LAST - d).days < 20 else 1) for d in days}


def data(**jump) -> dict[str, dict[int, float]]:
    return {k: series(jump.get(k, 0.0)) for k in ("eurusd", "y2", "gpr", "usdt", "btc")}


def test_a_strong_dollar_and_rate_and_a_fall_of_bitcoin_push_down():
    got = tc.trend(data(eurusd=-0.2, y2=0.2, btc=-0.2), LAST)
    assert got["push"] | {"tension": 0, "usdt": 0} == {"dollar": -1, "rate2y": -1, "tension": 0, "usdt": 0, "btc": -1}
    assert got["day"] == "2026-12-23" and got["score"] <= rules.DOWN and got["call"] == "DOWN"
    assert tc.trend(data(eurusd=0.2, y2=-0.2, btc=0.2), LAST)["call"] == "UP"


def test_the_same_result_as_the_frozen_rules():
    d = data(eurusd=0.1, gpr=0.3, usdt=0.2)
    o = LAST.toordinal()
    got = tc.trend(d, LAST)
    assert got["score"] == rules.scores(rules.pushes(d), o, o)[o]
    assert got["score"] == pytest.approx(sum(rules.SOURCES[k][0] * v for k, v in got["push"].items()))


def test_without_one_source_there_is_no_trend_and_the_message_has_no_value():
    d = data()
    d["gpr"] = {k: v for k, v in d["gpr"].items() if k < LAST.toordinal() - 20}
    with pytest.raises(ValueError, match="^no value from tension$"):
        tc.trend(d, LAST)


def reader(seen: list[str], pandas_bytes: bytes):
    days = [*reversed(DAYS), LAST + dt.timedelta(days=1)]      # each provider also sends the running day

    def read(url: str) -> bytes:
        seen.append(url)
        if "ecb" in url:
            return ("TIME_PERIOD,OBS_VALUE\n" + "".join(f"{d},1.1{d.day:02}\n" for d in days) + "2026-12-25,\n").encode()
        if "treasury" in url:
            year = int(url.split(".csv/")[1][:4])
            return ("\ufeffDate,\"1 Yr\",\"2 Yr\"\n" + "".join(f"{d:%m/%d/%Y},9,3.{d.day:02}\n" for d in days if d.year == year)).encode()
        if "coinmetrics" in url:
            return json.dumps({"data": [{"asset": "usdt", "time": f"{d}T00:00:00.000000000Z", "CapMrktCurUSD": f"{1e11 + d.day}"} for d in days]}).encode()
        if "bitstamp" in url:
            return json.dumps({"data": {"ohlc": [{"timestamp": str(int(dt.datetime(d.year, d.month, d.day, tzinfo=UTC).timestamp())), "close": str(50000 + d.day)} for d in days]}}).encode()
        return pandas_bytes
    return read


@pytest.fixture
def world(monkeypatch):
    """Five providers without a network. The tension file needs pandas, which only the hourly run installs."""
    monkeypatch.setattr(tc, "gpr", lambda read: read("https://www.matteoiacoviello.com/") and series(days=[*DAYS, LAST + dt.timedelta(days=1)]))
    seen: list[str] = []
    return seen, reader(seen, b"x")


def test_every_provider_is_read_and_the_running_day_is_left_out(world):
    seen, read = world
    d = tc.read_all(LAST, read)
    assert {k: max(v) for k, v in d.items()} == dict.fromkeys(d, LAST.toordinal())
    assert d["eurusd"][LAST.toordinal()] == 1.123 and d["y2"][LAST.toordinal()] == 3.23 and d["btc"][LAST.toordinal()] == 50023
    assert len(seen) == 6 and all(u.startswith("https://") for u in seen)      # the US Treasury has one file per year


def test_the_tension_file_is_read_with_its_own_columns():
    pandas = pytest.importorskip("pandas")
    import io
    f = io.BytesIO()
    pandas.DataFrame({"DAY": [20261221, 20261222], "GPRD": [101.5, float("nan")], "OTHER": [1.0, 2.0]}).to_stata(f, write_index=False)
    assert tc.gpr(lambda url: f.getvalue()) == {dt.date(2026, 12, 21).toordinal(): 101.5}


def published(tmp_path, trend):
    """A ledger whose last commit has the page, and whose new summary has no page yet."""
    (tmp_path / "summary.json").write_text(json.dumps({"page": {"trend": trend}}))
    for a in (["init", "-q"], ["add", "."], ["-c", "user.name=t", "-c", "user.email=t@example.com", "-c", "commit.gpgsign=false", "commit", "-qm", "x"]):
        subprocess.run(["git", "-C", str(tmp_path), *a], check=True)
    (tmp_path / "summary.json").write_text("{}")
    return tmp_path


def test_one_calculation_per_day(tmp_path, world):
    seen, fake = world
    read = lambda last: tc.trend(tc.read_all(last, fake), last)
    root = published(tmp_path, {"day": "2026-12-22", "call": "UP"})
    assert tc.current(root, NOW.replace(hour=2), read) == {"day": "2026-12-22", "call": "UP"} and not seen     # too early
    new = tc.current(root, NOW, read)
    assert new["day"] == "2026-12-23" and len(seen) == 6
    (tmp_path / "again").mkdir()
    assert tc.current(published(tmp_path / "again", new), NOW, read) == new and len(seen) == 6                 # already done


def test_the_first_run_and_a_failure(tmp_path, world, capsys):
    read = lambda last: tc.trend(tc.read_all(last, world[1]), last)

    def broken(last):
        raise OSError("raw 123.45")

    assert tc.current(tmp_path, NOW, broken) is None                                                          # no git, no page, no source
    old = {"day": "2026-12-22", "call": "NONE"}
    assert tc.current(published(tmp_path, old), NOW, broken) == old and "123.45" not in capsys.readouterr().out


def test_only_the_day_the_score_and_the_pushes_leave_the_file(tmp_path, world):
    got = tc.trend(tc.read_all(LAST, world[1]), LAST)
    assert set(got) == {"day", "score", "call", "push"} and set(got["push"]) == set(rules.SOURCES)
    assert abs(got["score"]) <= 1 and set(got["push"].values()) <= {-1, 0, 1}


@pytest.mark.parametrize("code, said", [
    ("import time; time.sleep(30)", "TimeoutExpired"), ("import sys; sys.exit('no value from usdt')", "no value from usdt"),
    ("import sys; sys.exit('HTTPError 123.45')", "ValueError")])
def test_a_slow_or_failed_calculation_is_stopped_and_the_old_trend_stays(tmp_path, monkeypatch, capsys, code, said):
    import sys
    real = subprocess.run

    def run(command, **k):
        return real([sys.executable, "-c", code] if "models.trend_card" in command else command, **k)

    old = {"day": "2026-12-22", "call": "UP"}
    root = published(tmp_path, old)
    monkeypatch.setattr(tc, "LIMIT_S", 1)
    monkeypatch.setattr(tc.subprocess, "run", run)
    assert tc.current(root, NOW) == old
    out = capsys.readouterr().out
    assert said in out and "123.45" not in out


@pytest.mark.parametrize("old", [None, {"day": "2026-12-22", "call": "UP"}])
def test_no_calculation_before_the_values_of_the_day_before_are_known(tmp_path, old):
    asked = []
    root = published(tmp_path, old) if old else tmp_path
    calculate = lambda last: asked.append(last) or {"day": last.isoformat()}
    for hour, minute in ((0, 0), (tc.FROM_HOUR - 1, 59)):
        assert tc.current(root, NOW.replace(hour=hour, minute=minute), calculate) == old and not asked
    assert tc.current(root, NOW.replace(hour=tc.FROM_HOUR, minute=0), calculate) == {"day": "2026-12-23"} and asked == [LAST]


def test_no_workflow_puts_another_repository_over_a_folder_of_this_one():
    """The fault of 25 Dec 2026: the private ETF store took the place of `research`, and the trend rules were gone."""
    root = Path(__file__).resolve().parents[1]
    ours = {p.split("/")[0] for p in subprocess.run(["git", "ls-files"], cwd=root, capture_output=True, text=True, check=True).stdout.split("\n") if "/" in p}
    used = [str(s["with"]["path"]) for f in (root / ".github/workflows").glob("*.yml") for j in yaml.safe_load(f.read_text())["jobs"].values()
            for s in j.get("steps", []) if str(s.get("uses", "")).startswith("actions/checkout") and "path" in s.get("with", {})]
    assert "research" in ours and "etf-store" in used and not {p.strip("./").split("/")[0] for p in used} & ours
