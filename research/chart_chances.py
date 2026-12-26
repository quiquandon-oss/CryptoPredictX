"""How far does Bitcoin go in 7 days, and what came after the rule we follow? (owner decision 230, 26 Dec 2026)

    python research/chart_chances.py <bitstamp.csv>     lines "time in ms, close, volume" for each 15 minutes, 2018 to 2023

Prints the numbers of docs/chart-chances.json. The page has the same numbers in site/index.html; tests/test_site_chances.py compares them.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from research.technical_signs import DAY, Bar, daily, ema, sma  # noqa: E402

AHEAD, WARM, STEP, FAR, HALF, END = 7, 210, 0.25, 10, 1_609_459_200_000, 1_704_067_200_000  # days, days, ATR, ATR, 1 Jan 2021, 1 Jan 2024


def usual_move(bars: list[Bar]) -> list[float]:
    """ATR 14: the usual size of one day."""
    return ema([max(b[2], bars[i - 1][4]) - min(b[3], bars[i - 1][4]) if i else b[2] - b[3] for i, b in enumerate(bars)], 1 / 14)


def rule(bars: list[Bar]) -> list[tuple[bool, bool, bool] | None]:
    """Each finished day: close above the average of 200 days, MACD above its own average, close above the highest price of the 20 days before."""
    c = [b[4] for b in bars]
    long = sma(c, 200)
    macd = [a - b for a, b in zip(ema(c, 2 / 13), ema(c, 2 / 27))]
    slow = ema(macd, 0.2)
    return [(c[i] > long[i], macd[i] > slow[i], c[i] > max(b[2] for b in bars[i - 20:i])) if i >= 199 else None for i in range(len(bars))]


def share(values: list[float], x: float) -> float:
    return round(100 * sum(v >= x for v in values) / len(values), 1)


def middle(values: list[float], q: float) -> float:
    """The value at the place q (0 to 1) of the sorted list."""
    s = sorted(values)
    at = q * (len(s) - 1)
    i = int(at)
    return s[i] + (at - i) * (s[min(i + 1, len(s) - 1)] - s[i])


def moves(bars: list[Bar]) -> list[tuple[int, float, float, float]]:
    """For each day: time, highest rise, deepest fall and end of the next 7 days, in usual daily moves."""
    atr = usual_move(bars)
    out = []
    for i in range(WARM, len(bars) - AHEAD):
        c, a, nxt = bars[i][4], atr[i], bars[i + 1:i + 1 + AHEAD]
        out.append((int(bars[i][0]), (max(b[2] for b in nxt) - c) / a, (c - min(b[3] for b in nxt)) / a, (nxt[-1][4] - c) / a))
    return out


def after_rule(bars: list[Bar]) -> tuple[int, int, int]:
    """Cases, cases with a higher price 7 days later, and the normal share of all days. After a case we wait 7 days."""
    on, last, cases = rule(bars), -AHEAD, []
    for i in range(WARM, len(bars)):
        if all(on[i]) and i - last >= AHEAD:
            last = i
            if i + AHEAD < len(bars):
                cases.append(bars[i + AHEAD][4] > bars[i][4])
    days = [bars[i + AHEAD][4] > bars[i][4] for i in range(WARM, len(bars) - AHEAD)]
    return len(cases), round(100 * sum(cases) / len(cases)), round(100 * sum(days) / len(days))


def main(path: str) -> None:
    bars = daily(path)
    if bars[-1][0] >= END or any(b[0] - a[0] != DAY for a, b in zip(bars, bars[1:])):
        sys.exit("Only full days before 2024: later prices belong to the sealed test.")
    m = moves(bars)
    grid = [k * STEP for k in range(int(FAR / STEP) + 1)]
    out = {"step": STEP, "up": [share([x[1] for x in m], g) for g in grid], "down": [share([x[2] for x in m], g) for g in grid],
           "range": [round(middle([x[3] for x in m], q), 2) for q in (.1, .9)], "rule": after_rule(bars)}
    print(json.dumps(out))
    old, new = [x for x in m if x[0] + AHEAD * DAY < HALF], [x for x in m if x[0] >= HALF]
    gap = max(abs(share([x[k] for x in old], g) - share([x[k] for x in new], g)) for k in (1, 2) for g in grid)
    lo, hi = (middle([x[3] for x in old], q) for q in (.1, .9))
    held = 100 * sum(lo <= x[3] <= hi for x in new) / len(new)
    print(f"{len(m)} days. Learned 2018-2020, checked 2021-2023: largest difference {gap:.1f} points; the range held {held:.0f}% of the days", file=sys.stderr)


if __name__ == "__main__":
    main(sys.argv[1])
