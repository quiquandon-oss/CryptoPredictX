"""Do the 8 signs of the technical page tell the direction of Bitcoin? (owner decision 222, 26 Dec 2026)

    python research/technical_signs.py <bitstamp.csv>     lines "time in ms, close, volume" for each 15 minutes, 2018 to 2023

The signs and the limit (4 of 8) were fixed before the first run. The page has its own code in site/index.html;
tests/test_site_analysis.py checks that both give the same answer.
"""
from __future__ import annotations

import statistics
import sys

DAY = 86_400_000
Bar = list[float]  # time, open, high, low, close, volume


def ema(a: list[float], k: float) -> list[float]:
    out, e = [], a[0]
    for x in a:
        e += k * (x - e)
        out.append(e)
    return out


def sma(a: list[float], n: int) -> list[float | None]:
    return [sum(a[i - n + 1:i + 1]) / n if i >= n - 1 else None for i in range(len(a))]


def sign(x: float) -> int:
    return (x > 0) - (x < 0)


def signs(bars: list[Bar]) -> list[dict[str, int] | None]:
    """The 8 votes of each bar: 1 up, -1 down, 0 neutral. The first 210 bars have none."""
    _, _, h, lo, c, v = (list(x) for x in zip(*bars))
    n = len(c)
    s20, s50, s200 = sma(c, 20), sma(c, 50), sma(c, 200)
    macd = [a - b for a, b in zip(ema(c, 2 / 13), ema(c, 2 / 27))]
    slow = ema(macd, 2 / 10)
    d = [0.0] + [c[i] - c[i - 1] for i in range(1, n)]
    gain, drop = ema([max(x, 0) for x in d], 1 / 14), ema([max(-x, 0) for x in d], 1 / 14)
    rises = [0.0] + [h[i] - h[i - 1] for i in range(1, n)]
    falls = [0.0] + [lo[i - 1] - lo[i] for i in range(1, n)]
    up = ema([max(a, 0) if a > b else 0 for a, b in zip(rises, falls)], 1 / 14)
    down = ema([max(b, 0) if b > a else 0 for a, b in zip(rises, falls)], 1 / 14)
    adx = ema([100 * abs(a - b) / (a + b) if a + b else 0 for a, b in zip(up, down)], 1 / 14)
    obv = [0.0]
    for i in range(1, n):
        obv.append(obv[-1] + sign(d[i]) * v[i])
    calm = sma(obv, 20)

    def middle(i: int, k: int) -> float:
        return (max(h[i - k + 1:i + 1]) + min(lo[i - k + 1:i + 1])) / 2

    out: list[dict[str, int] | None] = []
    for i in range(n):
        if i < 210:
            out.append(None)
            continue
        a, b = (middle(i - 26, 9) + middle(i - 26, 26)) / 2, middle(i - 26, 52)
        rsi = 100 * gain[i] / (gain[i] + drop[i]) if gain[i] + drop[i] else 50
        out.append({"long": sign(c[i] - s200[i]), "cross": sign(s50[i] - s200[i]), "short": sign(c[i] - s20[i]),
                    "cloud": 1 if c[i] > max(a, b) else -1 if c[i] < min(a, b) else 0,
                    "strength": sign(up[i] - down[i]) if adx[i] >= 20 else 0,
                    "rsi": 1 if rsi > 55 else -1 if rsi < 45 else 0, "macd": sign(macd[i] - slow[i]), "volume": sign(obv[i] - calm[i])})
    return out


def daily(path: str) -> list[Bar]:
    days: dict[int, Bar] = {}
    with open(path) as f:
        for line in f:
            t, p, q = line.split(",")
            day, price = int(t) // DAY, float(p)
            b = days.setdefault(day, [day * DAY, price, price, price, price, 0.0])
            b[2], b[3], b[4], b[5] = max(b[2], price), min(b[3], price), price, b[5] + float(q)
    return [days[k] for k in sorted(days)]


def main(path: str) -> None:
    bars = daily(path)
    close, votes = [b[4] for b in bars], signs(bars)
    for ahead in (1, 7, 30):
        for name, test in (("all", lambda s: True), ("up", lambda s: s >= 4), ("mixed", lambda s: abs(s) < 4), ("down", lambda s: s <= -4)):
            moves = [close[i + ahead] / close[i] - 1 for i, v in enumerate(votes) if v and i + ahead < len(close) and test(sum(v.values()))]
            print(f"{ahead:2} days, {name:5}: {len(moves):4} cases, higher in {100 * sum(m > 0 for m in moves) / len(moves):.0f}%, middle move {100 * statistics.median(moves):+.1f}%")


if __name__ == "__main__":
    main(sys.argv[1])
