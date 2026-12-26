"""Is Bitcoin near a bottom? Ten signs, once a day (owner decisions 223 and 225, 26 Dec 2026). Not proven; it never enters a forecast.

    python -m models.bottom_card <day>        the answer of one day, as JSON
    python -m models.bottom_card test <day>   the test on all days since 2014 (docs/market-bottom.md)

The rule was fixed before the total was tested. Each sign counts one point: 0 to 3 no, 4 to 6 maybe, 7 to 10 strong.
The same code gives the answer of today and the old cases. Only the day, small rounded results and dates leave this file.
Sources: Coin Metrics (CC BY-NC 4.0); Fear & Greed Index of alternative.me.
"""
from __future__ import annotations

import datetime as dt
import json
import statistics
import subprocess
import sys
from pathlib import Path
from typing import Any, Callable

from models.free_sources import fetch
from models.trend_card import previous

FROM_HOUR = 4          # UTC, one hour after the 3-month trend: the two never start in the same hour
LIMIT_S = 40           # seconds: after that, the page goes on with the last answer
LONG = 1400            # days in 200 weeks
MAYBE, STRONG = 4, 7
SAME_CASE = 60         # days: a new strong day within this time belongs to the same case
YEAR = 365
# Name: (limit, "below" or "from"). The sign is on when the value is below the limit, or at the limit and above.
SIGNS = {
    "top": (-50.0, "to"),        # close against the highest close so far, %
    "long": (0.0, "below"),      # close against the mean of 1,400 days, %
    "half": (-30.0, "below"),    # close against the mean of 200 days, %
    "rsi": (35.0, "to"),         # RSI (14) of closes 7 days apart
    "owners": (1.0, "below"),    # MVRV: market value / value when each coin last moved
    "usdt": (95.0, "above"),     # value of all USDT / price of Bitcoin, % of its highest in 730 days
    "income": (50.0, "below"),   # value of new coins of the day, % of the mean of 365 days
    "power": (0.0, "below"),     # computing power: mean of 30 days against the mean of 60 days, %
    "fear": (25.0, "to"),        # Fear & Greed, mean of 30 days
    "months": (12.0, "from"),    # months since the highest close (one month is 365/12 days)
}
Read = Callable[[str], Any]


def is_on(name: str, value: float | None) -> bool:
    if value is None:
        return False
    limit, how = SIGNS[name]
    return {"below": value < limit, "to": value <= limit, "above": value > limit, "from": value >= limit}[how]


def coin_metrics(read: Read, asset: str, metrics: str, last: dt.date) -> dict[str, dict[str, float]]:
    url = (f"https://community-api.coinmetrics.io/v4/timeseries/asset-metrics?assets={asset}&metrics={metrics}"
           f"&frequency=1d&page_size=10000&start_time=2010-07-18&end_time={last}")
    rows = json.loads(read(url))["data"]
    return {r["time"][:10]: {k: float(r[k]) for k in metrics.split(",") if r.get(k)} for r in rows}


def read_all(last: dt.date, read: Read) -> dict[str, Any]:
    fear = json.loads(read("https://api.alternative.me/fng/?limit=0"))["data"]
    return {"btc": coin_metrics(read, "btc", "PriceUSD,CapMVRVCur,IssTotUSD,HashRate", last),
            "usdt": coin_metrics(read, "usdt", "CapMrktCurUSD", last),
            "fear": {dt.datetime.fromtimestamp(int(r["timestamp"]), dt.timezone.utc).date().isoformat(): float(r["value"]) for r in fear}}


def rsi(closes: list[float]) -> float:
    gain = drop = 0.0
    for i, (a, b) in enumerate(zip(closes, closes[1:])):
        up, down = max(b - a, 0.0), max(a - b, 0.0)
        gain, drop = (up, down) if i == 0 else (gain + (up - gain) / 14, drop + (down - drop) / 14)
    return 100 * gain / (gain + drop) if gain + drop else 50.0


class History:
    """All series on the days with a Bitcoin price, without a hole."""

    def __init__(self, data: dict[str, Any], last: dt.date):
        btc = data["btc"]
        self.days = sorted(d for d, v in btc.items() if v.get("PriceUSD", 0) > 0 and d <= last.isoformat())
        if not self.days or self.days[-1] != last.isoformat():
            raise ValueError("no value from Coin Metrics for this day")
        if (last - dt.date.fromisoformat(self.days[0])).days != len(self.days) - 1:
            raise ValueError("no value from Coin Metrics for each day")
        self.price = [btc[d]["PriceUSD"] for d in self.days]
        self.mvrv, self.income, self.power = ([btc[d].get(k) for d in self.days] for k in ("CapMVRVCur", "IssTotUSD", "HashRate"))
        self.fear = [data["fear"].get(d) for d in self.days]
        self.usdt = [(data["usdt"].get(d, {}).get("CapMrktCurUSD", 0) / p) or None for d, p in zip(self.days, self.price)]
        self.top, best = [], 0
        for i, p in enumerate(self.price):
            best = i if p > self.price[best] else best
            self.top.append(best)

    @staticmethod
    def mean(a: list[float | None], i: int, n: int, need: int | None = None) -> float | None:
        x = [v for v in a[max(0, i - n + 1):i + 1] if v is not None]
        return sum(x) / len(x) if i >= n - 1 and len(x) >= (need or n) else None

    def values(self, i: int) -> dict[str, float | None]:
        p, top = self.price[i], self.top[i]
        long, half = self.mean(self.price, i, LONG), self.mean(self.price, i, 200)
        year, d30, d60 = self.mean(self.income, i, YEAR), self.mean(self.power, i, 30), self.mean(self.power, i, 60)
        ratio = [v for v in self.usdt[max(0, i - 729):i + 1] if v is not None]
        return {"top": 100 * (p / self.price[top] - 1), "long": long and 100 * (p / long - 1), "half": half and 100 * (p / half - 1),
                "rsi": rsi(self.price[i % 7:i + 1:7][-120:]), "owners": self.mvrv[i],
                "usdt": 100 * ratio[-1] / max(ratio) if len(ratio) > 700 and self.usdt[i] else None,
                "income": 100 * self.income[i] / year if year and self.income[i] else None,
                "power": 100 * (d30 / d60 - 1) if d30 and d60 else None,
                "fear": self.mean(self.fear, i, 30, 25), "months": (i - top) / (YEAR / 12)}

    def points(self) -> dict[int, int]:
        """The points of each day since the first one with a mean of 200 weeks. A source that did not exist yet gives no point."""
        return {i: sum(is_on(k, v) for k, v in self.values(i).items()) for i in range(LONG, len(self.days))}

    def cases(self, points: dict[int, int]) -> list[dict[str, Any]]:
        """Each time the answer was strong: first and last day, most points, deepest later fall within a year, and the change after one year."""
        found: list[list[int]] = []
        for i, n in points.items():
            if n >= STRONG:
                if found and i - found[-1][1] <= SAME_CASE:
                    found[-1][1] = i
                else:
                    found.append([i, i])
        return [{"first": self.days[a], "last": self.days[b], "most": max(points[i] for i in range(a, b + 1)),
                 "fell_pct": round(100 * (min(self.price[a:a + YEAR + 1]) / self.price[a] - 1), 1),
                 "year_pct": round(100 * (self.price[a + YEAR] / self.price[a] - 1), 1) if a + YEAR < len(self.price) else None} for a, b in found]


def card(data: dict[str, Any], last: dt.date) -> dict[str, Any]:
    h = History(data, last)
    values = h.values(len(h.days) - 1)
    missing = [k for k, v in values.items() if v is None]
    if missing:
        raise ValueError(f"no value from {', '.join(missing)}")
    points = h.points()
    return {"day": last.isoformat(), "points": points[len(h.days) - 1],
            "signs": {k: [round(v, 2 if k == "owners" else 1), is_on(k, v)] for k, v in values.items()}, "cases": h.cases(points)}


def alone(last: dt.date) -> dict[str, Any]:
    """The calculation in its own process: a source that never ends its answer can be stopped."""
    done = subprocess.run([sys.executable, "-m", "models.bottom_card", last.isoformat()], capture_output=True, text=True, timeout=LIMIT_S)
    if done.returncode:
        raise ValueError(done.stderr.strip().splitlines()[-1] if done.stderr.startswith("no value from") else "stopped")
    return json.loads(done.stdout)


def current(root: Path, now: dt.datetime, calculate: Callable[[dt.date], dict[str, Any]] = alone) -> dict[str, Any] | None:
    """One calculation per day. If it fails, the last answer stays with its own day and the next run tries again."""
    before, last = previous(root, "bottom"), now.date() - dt.timedelta(days=1)
    if now.hour < FROM_HOUR or (before and before["day"] >= last.isoformat()):
        return before
    try:
        return calculate(last)
    except Exception as e:  # never a stop of the page
        print(f"page data: no new bottom signs ({type(e).__name__}{': ' + str(e) if isinstance(e, ValueError) and str(e).startswith('no value from') else ''})")
        return before


def test(data: dict[str, Any], last: dt.date) -> None:
    h = History(data, last)
    points, p = h.points(), h.price
    print(f"{h.days[LONG]} to {h.days[-1]}")
    for name, low, high in (("no", 0, MAYBE - 1), ("maybe", MAYBE, STRONG - 1), ("strong", STRONG, len(SIGNS)), ("all", 0, len(SIGNS))):
        days = [i for i, n in points.items() if low <= n <= high]
        after = {n: [p[i + n] / p[i] - 1 for i in days if i + n < len(p)] for n in (90, YEAR)}
        print(f"{name:7}{len(days):5} days" + "".join(f" | {n} days later: {len(x)} known, higher {100 * sum(v > 0 for v in x) / len(x):.0f}%, "
              f"middle {100 * statistics.median(x):+.0f}%, worst {100 * min(x):+.0f}%" for n, x in after.items() if x))
    for c in h.cases(points):
        print(c)


if __name__ == "__main__":
    asked = dt.date.fromisoformat(sys.argv[-1])
    try:
        got = read_all(asked, fetch)
        test(got, asked) if sys.argv[1] == "test" else print(json.dumps(card(got, asked)))
    except Exception as e:  # one line without a value
        sys.exit(str(e) if isinstance(e, ValueError) and str(e).startswith("no value from") else type(e).__name__)
