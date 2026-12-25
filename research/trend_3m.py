"""3-month Bitcoin trend: frozen rules and the one-time test (owner decision 98, 24 Dec 2026). Text: docs/trend-3m-protocol-v1.md

    python research/trend_3m.py <folder> development            old data, 2015 to 2023
    python research/trend_3m.py <folder> final --open-sealed    1 Jan 2024 and later: one time only, after the review

<folder> holds `btc.csv`, `eurusd.csv`, `y2.csv`, `gpr.csv` and `usdt.csv`, each with lines `YYYY-MM-DD,value`.
Standard library only. Research: no workflow runs this file.
"""
from __future__ import annotations

import csv
import datetime as dt
import hashlib
import json
import math
import random
import sys
from pathlib import Path

HORIZON = 90
BACK = 30                     # each source: its change (tension: its mean) over 30 days
WINDOW, MIN_PAST = 365, 120   # "strong" = top or bottom 20% of its own values of the 365 days before
TAIL = 0.2
CARRY = 5                     # a weekend or holiday keeps the last value for 5 days at most
# source: (weight, direction for Bitcoin when it goes up, days of delay before we may use a value)
SOURCES = {"dollar": (0.30, -1, 0), "rate2y": (0.20, -1, 0), "tension": (0.20, -1, 8), "usdt": (0.15, 1, 1), "btc": (0.15, 1, 0)}
UP, DOWN = 0.15, -0.45        # the score from which the app says "probably up" or "probably down"
SEALED = dt.date(2024, 1, 1)
DRAWS, SEED = 2000, 20261224
RESULT = Path(__file__).resolve().parents[1] / "docs" / "trend-3m-final-result.json"

Days = dict[int, float]


def read(path: Path) -> Days:
    out = {}
    with path.open(newline="") as f:
        for day, value in csv.reader(f):
            out[dt.date.fromisoformat(day).toordinal()] = float(value)
    return out


def carried(x: Days, day: int) -> float | None:
    return next((x[d] for d in range(day, day - CARRY - 1, -1) if d in x), None)


def change(x: Days) -> Days:
    return {d: x[d] - old for d in x if (old := carried(x, d - BACK)) is not None}


def mean(x: Days) -> Days:
    out = {}
    for d in x:
        w = [x[i] for i in range(d - BACK + 1, d + 1) if i in x]
        if len(w) >= BACK // 2:
            out[d] = sum(w) / len(w)
    return out


def quantile(v: list[float], q: float) -> float:
    pos = q * (len(v) - 1)
    lo = int(pos)
    return v[lo] + (v[min(lo + 1, len(v) - 1)] - v[lo]) * (pos - lo)


def strong(x: Days) -> dict[int, int]:
    """+1 strong rise, -1 strong fall, 0 normal. Compared only with values of earlier days."""
    out = {}
    for d in x:
        past = sorted(x[i] for i in range(d - WINDOW, d) if i in x)
        if len(past) >= MIN_PAST:
            out[d] = (x[d] > quantile(past, 1 - TAIL)) - (x[d] < quantile(past, TAIL))
    return out


def pushes(data: dict[str, Days]) -> dict[str, dict[int, int]]:
    """The push of each source on Bitcoin (+1, 0, -1) on the day on which we could know it."""
    log = lambda x: {d: math.log(v) for d, v in x.items()}
    ready = {"dollar": change({d: -v for d, v in log(data["eurusd"]).items()}), "rate2y": change(data["y2"]),
             "tension": mean(log(data["gpr"])), "usdt": change(log(data["usdt"])), "btc": change(log(data["btc"]))}
    return {k: {d + SOURCES[k][2]: SOURCES[k][1] * s for d, s in strong(x).items()} for k, x in ready.items()}


def scores(push: dict[str, dict[int, int]], first: int, last: int) -> Days:
    """The weighted sum. A day without all five sources has no score."""
    out = {}
    for d in range(first, last + 1):
        v = {k: carried(p, d) for k, p in push.items()}
        if all(x is not None for x in v.values()):
            out[d] = round(sum(SOURCES[k][0] * x for k, x in v.items()), 6)
    return out


def call(score: float) -> int:
    return 1 if score >= UP else -1 if score <= DOWN else 0


def outcomes(btc: Days, first: int, last: int) -> dict[int, bool]:
    """Was Bitcoin higher 90 days later? Only days whose end price is inside the period."""
    return {d: btc[d + HORIZON] > btc[d] for d in range(first, last - HORIZON + 1) if d in btc and d + HORIZON in btc}


def edge(pairs: list[tuple[int, bool]]) -> tuple[float, float]:
    """Share of right calls, and the share that the same calls get by luck."""
    n = len(pairs)
    up_calls, ups = sum(c > 0 for c, _ in pairs) / n, sum(u for _, u in pairs) / n
    return sum((c > 0) == u for c, u in pairs) / n, up_calls * ups + (1 - up_calls) * (1 - ups)


def separate(days: list[int], calls: list[int], real: list[bool], luck: float) -> dict:
    """The honest size of the test: only days that are 90 days apart. There are 90 possible first days, so 90 small
    samples. They overlap with each other: this shows how much the result depends on the first day, not a chance."""
    at, samples = {d: i for i, d in enumerate(days)}, []
    for start in range(days[0], days[0] + HORIZON):
        i = [at[d] for d in range(start, days[-1] + 1, HORIZON) if d in at and calls[at[d]]]
        if i:
            samples.append((len(i), sum((calls[j] > 0) == real[j] for j in i)))
    share = [r / n for n, r in samples]

    def spread(values: list) -> list:
        v = sorted(values)
        return [round(x, 3) for x in (v[0], v[len(v) // 2], v[-1])]

    return {"calls": spread([n for n, _ in samples]), "right_calls": spread([r for _, r in samples]), "right_share": spread(share),
            "starts_better_than_luck": round(sum(b > luck for b in share) / HORIZON, 3)}


def judge(score: Days, up: dict[int, bool], rng: random.Random | None = None) -> dict:
    """An exploratory check, never a proof. It "agrees" with the old data when all four are true: 5 points
    better than luck; better than 80% of the date shifts; better than luck for 80% of the 90 first days, counting only separate
    cases; better than luck in most years."""
    rng = rng or random.Random(SEED)
    days = sorted(d for d in up if d in score)
    calls, real = [call(score[d]) for d in days], [up[d] for d in days]
    shown = [(c, u) for c, u in zip(calls, real) if c]
    if len(shown) < 60 or len(days) <= 120:
        return {"days": len(days), "shown": len(shown), "agrees": False, "reason": "too few days with a call"}
    right, luck = edge(shown)
    below = tries = 0
    for _ in range(DRAWS):
        k = rng.randrange(60, len(days) - 60)
        moved = [(c, u) for c, u in zip(calls[k:] + calls[:k], real) if c]
        a, b = edge(moved)
        tries, below = tries + 1, below + (a - b < right - luck)
    years = {}
    for d, c, u in zip(days, calls, real):
        if c:
            years.setdefault(dt.date.fromordinal(d).year, []).append((c, u))
    good = {y: (lambda e: e[0] > e[1])(edge(v)) for y, v in years.items() if len(v) >= 20}
    alone = separate(days, calls, real, luck)
    higher = {n: [u for c, u in zip(calls, real) if c == w] for n, w in (("up", 1), ("not clear", 0), ("down", -1))}
    chance = below / tries
    return {"days": len(days), "shown": len(shown), "right": round(right, 3), "luck": round(luck, 3), "chance": round(chance, 3),
            "separate_cases": alone, "years": good, "bitcoin_higher_after": {n: (round(sum(v) / len(v), 3) if v else None, len(v)) for n, v in higher.items()},
            "status": "exploratory: no proof that the signal forecasts better", "agrees": right - luck >= 0.05 and chance >= 0.8 and alone["starts_better_than_luck"] >= 0.8 and 2 * sum(good.values()) > len(good)}


def main(argv: list[str]) -> int:
    if len(argv) < 3:
        sys.exit("usage: trend_3m.py <folder> development | final --open-sealed")
    folder, mode = Path(argv[1]), argv[2]
    if mode == "final" and RESULT.exists():
        sys.exit(f"stop: the final test ran already, see {RESULT.name}")
    data = {k: read(folder / f"{k}.csv") for k in ("btc", "eurusd", "y2", "gpr", "usdt")}
    newest, sealed = max(max(x) for x in data.values()), SEALED.toordinal()
    if mode == "development":
        if newest >= sealed:
            sys.exit("stop: the folder holds data of the sealed test period")
        first, last = dt.date(2015, 1, 1).toordinal(), sealed - 1
    elif mode == "final" and "--open-sealed" in argv:
        first, last = sealed, dt.date(2026, 12, 18).toordinal()
    else:
        sys.exit("usage: trend_3m.py <folder> development | final --open-sealed")
    result = judge(scores(pushes(data), first, last), outcomes(data["btc"], first, last))
    if mode == "final":
        result["files_sha256"] = {k: hashlib.sha256((folder / f"{k}.csv").read_bytes()).hexdigest() for k in data}
        result["script_sha256"] = hashlib.sha256(Path(__file__).read_bytes()).hexdigest()
        with RESULT.open("x") as f:                                  # "x": never writes over an earlier result
            f.write(json.dumps(result, indent=1) + "\n")
    for k, v in result.items():
        print(k, v)
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
