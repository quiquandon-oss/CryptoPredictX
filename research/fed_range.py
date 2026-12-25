"""How wide is the Bitcoin range after a US central bank decision? (owner decisions 190 to 192). Exploration on 2018 to 2023 only.

    python research/fed_range.py <folder with bitstamp.csv of research/g5_data.py>

It makes the live Chronos forecast (1,024 prices, 1 and 4 hours) at the hour of each planned decision and, for 4 hours,
also 2 hours before it; and at the same hours one week before and after ("normal weeks"). Score: pinball loss of the nine
deciles, divided by the 30-day volatility. The range is made wider around its middle by a factor from 1.0 to 3.0.
  all     the best factor on all 47 decisions: the settings of models/fed_range.py
  yearly  a fair check: for each year from 2019, the factor comes only from earlier years
Needs the packages of models/worker. About 3 minutes. The result is in docs/fed-range.md.
"""
from __future__ import annotations

import datetime as dt
import math
import sys
from pathlib import Path
from zoneinfo import ZoneInfo

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from models import g5_history as g  # noqa: E402
from models.challengers import LEVELS  # noqa: E402

# Planned decisions, 14:00 New York time (federalreserve.gov, monetary policy statements). Unplanned ones are left out.
DAYS = """
    2018-01-31 2018-03-21 2018-05-02 2018-06-13 2018-08-01 2018-09-26 2018-11-08 2018-12-19 2019-01-30 2019-03-20
    2019-05-01 2019-06-19 2019-07-31 2019-09-18 2019-10-30 2019-12-11 2020-01-29 2020-04-29 2020-06-10 2020-07-29
    2020-09-16 2020-11-05 2020-12-16 2021-01-27 2021-03-17 2021-04-28 2021-06-16 2021-07-28 2021-09-22 2021-11-03
    2021-12-15 2022-01-26 2022-03-16 2022-05-04 2022-06-15 2022-07-27 2022-09-21 2022-11-02 2022-12-14 2023-02-01
    2023-03-22 2023-05-03 2023-06-14 2023-07-26 2023-09-20 2023-11-01 2023-12-13
""".split()
HOUR, WEEK = 3_600_000, 7 * 86_400_000
FACTORS = np.arange(1, 3.01, 0.1)
Q = np.array(LEVELS)


def loss(q: np.ndarray, y: np.ndarray, factor: float = 1.0) -> np.ndarray:
    middle = q[:, 4:5]
    d = y[:, None] - (middle + factor * (q - middle))
    return 2 * np.where(d >= 0, Q * d, (Q - 1) * d).mean(1)


def inside(q: np.ndarray, y: np.ndarray, factor: float | np.ndarray = 1.0) -> float:
    return float(np.mean((y >= q[:, 4] + factor * (q[:, 0] - q[:, 4])) & (y <= q[:, 4] + factor * (q[:, 8] - q[:, 4]))))


def rows(h: g.History, times: list[int], hours: int) -> list[tuple[int, int, int, int]]:
    """(bar, decision, 0 for the decision or -1 / 1 for a normal week, year). A gap in the prices leaves an origin out."""
    pos, out = {int(t): i for i, t in enumerate(h.ends)}, []
    for j, t in enumerate(times):
        for week in (-1, 0, 1):
            for before in (0, 2) if hours == 4 else (0,):
                i = pos.get(t + week * WEEK - before * HOUR)
                if i is not None and i >= 1100 and i + 16 < len(h.log) and not np.isnan(h.log[[i, i + 4, i + 16]]).any() and h.vol[30][i] > 0:
                    out.append((i, j, week, int(DAYS[j][:4])))
    return out


def main(argv: list[str]) -> int:
    from models.worker.worker import ModelRuntime
    close, _ = g.load([Path(argv[1]) / "bitstamp.csv"], g.DEV_START, g.SEALED_START)
    h = g.History(close, g.DEV_START)
    times = [g.ms(dt.datetime.fromisoformat(d).replace(hour=14, tzinfo=ZoneInfo("America/New_York"))) for d in DAYS]
    filled = close[np.maximum.accumulate(np.where(np.isnan(close), 0, np.arange(len(close))))]
    run, made = ModelRuntime(), {}
    if "chronos" in run.load_errors:
        raise SystemExit(run.load_errors["chronos"])

    def chronos(i: int) -> dict:
        if i not in made:
            c = [{"close": float(p), "close_time_ms": int(t)} for p, t in zip(filled[i - 1023:i + 1], h.ends[i - 1023:i + 1])]
            made[i] = run._chronos_quantiles([{"symbol": "BTC", "candles": c}], {"BTC": math.log(filled[i])})
        return made[i]

    for hours in (1, 4):
        r = np.array(rows(h, times, hours))
        i, steps = r[:, 0], 4 * hours
        q = np.array([chronos(int(k))["BTC", f"{hours}h"] for k in i])
        y, scale = h.log[i + steps] - h.log[i], h.vol[30][i] * math.sqrt(steps)
        event, normal = r[:, 2] == 0, r[:, 2] != 0
        table = np.stack([loss(q, y, f) / scale for f in FACTORS])
        best = lambda use: int(np.argmin(table[:, use].mean(1)))
        print(f"{hours} h, all: {len(set(r[event, 1]))} decisions, factor {FACTORS[best(event)]:.1f}, inside the 80% range {inside(q[event], y[event]):.0%} -> "
              f"{inside(q[event], y[event], FACTORS[best(event)]):.0%}, normal weeks {inside(q[normal], y[normal]):.0%}")
        pick = np.array([best(event & (r[:, 3] < year)) if year >= 2019 else 0 for year in r[:, 3]])
        use = event & (r[:, 3] >= 2019)
        old, new = table[0, use].mean(), table[pick[use], np.flatnonzero(use)].mean()
        print(f"{hours} h, yearly: {len(set(r[use, 1]))} decisions, loss {100 * (new / old - 1):+.1f}%, inside {inside(q[use], y[use]):.0%} -> "
              f"{inside(q[use], y[use], FACTORS[pick[use]]):.0%}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
