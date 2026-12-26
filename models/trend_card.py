"""The 3-month Bitcoin trend of today for the app (owner decisions 97, 98 and 108, December 2026). A test, not proven.

The calculation is the frozen one in `research/trend_3m.py`; the text is `docs/trend-3m-protocol-v1.md`. This file only
reads the newest values of the five sources, once a day. It makes no comparison with later prices and shows no signal of
an earlier day: the days up to 18 Dec 2026 belong to the final test, which has not run.

Raw values stay in memory. Only the day, the score and the push of each source (+1, 0, -1) leave this file.
Sources: ECB; US Treasury; Caldara and Iacoviello (CC BY); Coin Metrics (CC BY-NC 4.0); Bitstamp.
"""
from __future__ import annotations

import csv
import datetime as dt
import io
import json
import math
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any, Callable

from models.free_sources import fetch
from research import trend_3m as rules

FROM_HOUR = 3        # UTC. From then on, the values of the day before are known.
LIMIT_S = 50         # seconds for all five sources: after that, the page goes on without a new trend
HISTORY = 460        # days: 365 to compare with, 30 of change, 5 carried, 8 of delay, and some room
Read = Callable[[str], bytes]


def day(text: str, form: str = "%Y-%m-%d") -> int:
    return dt.datetime.strptime(text, form).toordinal()


def eurusd(read: Read, first: dt.date) -> rules.Days:
    body = read(f"https://data-api.ecb.europa.eu/service/data/EXR/D.USD.EUR.SP00.A?startPeriod={first}&format=csvdata")
    return {day(r["TIME_PERIOD"]): float(r["OBS_VALUE"]) for r in csv.DictReader(io.StringIO(body.decode("utf-8-sig"))) if r["OBS_VALUE"]}


def y2(read: Read, first: dt.date, last: dt.date) -> rules.Days:
    out = {}
    for year in range(first.year, last.year + 1):
        body = read(f"https://home.treasury.gov/resource-center/data-chart-center/interest-rates/daily-treasury-rates.csv/{year}/all"
                    f"?type=daily_treasury_yield_curve&field_tdr_date_value={year}&_format=csv")
        out |= {day(r["Date"], "%m/%d/%Y"): float(r["2 Yr"]) for r in csv.DictReader(io.StringIO(body.decode("utf-8-sig"))) if r["2 Yr"]}
    return out


def gpr(read: Read) -> rules.Days:
    import pandas  # installed for the AI models of the hourly run
    table = pandas.read_stata(io.BytesIO(read("https://www.matteoiacoviello.com/gpr_files/data_gpr_daily_recent.dta")), columns=["DAY", "GPRD"])
    return {day(str(int(d)), "%Y%m%d"): float(v) for d, v in zip(table["DAY"], table["GPRD"]) if v == v}


def usdt(read: Read, first: dt.date, last: dt.date) -> rules.Days:
    body = read("https://community-api.coinmetrics.io/v4/timeseries/asset-metrics?assets=usdt&metrics=CapMrktCurUSD&frequency=1d"
                f"&page_size=1000&start_time={first}&end_time={last}")
    return {day(r["time"][:10]): float(r["CapMrktCurUSD"]) for r in json.loads(body)["data"] if r.get("CapMrktCurUSD")}


def btc(read: Read, first: dt.date) -> rules.Days:
    start = int(dt.datetime(first.year, first.month, first.day, tzinfo=dt.timezone.utc).timestamp())
    body = read(f"https://www.bitstamp.net/api/v2/ohlc/btcusd/?step=86400&limit=1000&start={start}")
    return {dt.datetime.fromtimestamp(int(r["timestamp"]), dt.timezone.utc).toordinal(): float(r["close"]) for r in json.loads(body)["data"]["ohlc"]}


def read_all(last: dt.date, read: Read) -> dict[str, rules.Days]:
    first = last - dt.timedelta(days=HISTORY)
    jobs = {"eurusd": lambda: eurusd(read, first), "y2": lambda: y2(read, first, last), "gpr": lambda: gpr(read),
            "usdt": lambda: usdt(read, first, last), "btc": lambda: btc(read, first)}
    with ThreadPoolExecutor(len(jobs)) as pool:
        futures = {k: pool.submit(job) for k, job in jobs.items()}
        # A value of a later day never enters: the last Bitcoin day of the provider is still running.
        return {k: {d: v for d, v in f.result().items() if first.toordinal() <= d <= last.toordinal() and math.isfinite(v) and v > 0}
                for k, f in futures.items()}


def trend(data: dict[str, rules.Days], last: dt.date) -> dict[str, Any]:
    """The frozen rules for one day. Without all five sources there is no trend."""
    d, push = last.toordinal(), rules.pushes(data)
    score = rules.scores(push, d, d).get(d)
    if score is None:
        missing = [k for k, p in push.items() if rules.carried(p, d) is None]
        raise ValueError(f"no value from {', '.join(missing)}")
    return {"day": last.isoformat(), "score": score, "call": {1: "UP", 0: "NONE", -1: "DOWN"}[rules.call(score)],
            "push": {k: rules.carried(p, d) for k, p in push.items()}}


def previous(root: Path, part: str = "trend") -> dict[str, Any] | None:
    """The trend (or another daily part) of the last published page: the report has already written a new summary without it."""
    done = subprocess.run(["git", "-C", str(root), "show", "HEAD:summary.json"], capture_output=True, text=True)
    try:
        return json.loads(done.stdout)["page"].get(part)
    except (KeyError, TypeError, ValueError, AttributeError):
        return None


def alone(last: dt.date) -> dict[str, Any]:
    """The calculation in its own process: a source that never ends its answer can be stopped."""
    done = subprocess.run([sys.executable, "-m", "models.trend_card", last.isoformat()], capture_output=True, text=True, timeout=LIMIT_S)
    if done.returncode:
        raise ValueError(done.stderr.strip().splitlines()[-1] if done.stderr.startswith("no value from") else "stopped")
    return json.loads(done.stdout)


def current(root: Path, now: dt.datetime, calculate: Callable[[dt.date], dict[str, Any]] = alone) -> dict[str, Any] | None:
    """One calculation per day. If it fails, the last trend stays with its own day and the next run tries again."""
    before, last = previous(root), now.date() - dt.timedelta(days=1)
    if now.hour < FROM_HOUR or (before and before["day"] >= last.isoformat()):
        return before
    try:
        return calculate(last)
    except Exception as e:  # never the values, never a stop of the page
        print(f"page data: no new 3-month trend ({type(e).__name__}{': ' + str(e) if isinstance(e, ValueError) and str(e).startswith('no value from') else ''})")
        return before


if __name__ == "__main__":
    asked = dt.date.fromisoformat(sys.argv[1])
    try:
        print(json.dumps(trend(read_all(asked, lambda url: fetch(url, raw=True)), asked)))
    except Exception as e:  # one line without a value
        sys.exit(str(e) if isinstance(e, ValueError) and str(e).startswith("no value from") else type(e).__name__)
