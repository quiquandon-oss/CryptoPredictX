"""Is the Bitcoin market crowded? (owner decision 197, 25 Dec 2026). A description of now, never a forecast and never an input of one.

Hourly, from Hyperliquid (no key, already a provider of this app):
  funding   what buyers of the future pay each hour to sellers. The mean of the last 24 hours is compared with each of the 29 days before.
  open bets open interest in BTC. The provider gives only the value of now, so one row an hour goes to `context/market/<YYYY-MM>.jsonl`
            and the change is measured against our own row of 24 hours before.
From the ledger: open calls and puts (`context/options`). They are shown but do not count: calls are normally more than puts.

The limits below were fixed before the first value was seen. They are simple steps, not the result of a test.
"""
from __future__ import annotations

import datetime as dt
import json
import math
from pathlib import Path
from typing import Any, Callable

from models.challengers import HOUR_MS, iso, read_jsonl
from models.free_sources import HYPERLIQUID, fetch

DAYS, MIN_DAYS = 30, 20
NORMAL = 0.0000125              # the fixed part of the hourly funding: with no crowd, buyers pay this
FOLDER = "context/market"
Ask = Callable[[dict[str, Any]], Any]


def ask(body: dict[str, Any]) -> Any:
    return json.loads(fetch(HYPERLIQUID, body))


def number(v: Any) -> float:
    x = float(v)
    if not math.isfinite(x):
        raise ValueError("not a number")
    return x


def funding(now: int, get: Ask) -> tuple[float, int]:
    """Mean hourly funding of the last 24 hours, and on how many % of the days before it was lower."""
    start, rows = now - DAYS * 24 * HOUR_MS, {}
    for _ in range(4):          # the provider gives at most 500 rows in one answer
        page = get({"type": "fundingHistory", "coin": "BTC", "startTime": start})
        rows.update({int(r["time"]): number(r["fundingRate"]) for r in page})
        if not page or max(rows) >= now - HOUR_MS or max(rows) < start:
            break
        start = max(rows) + 1
    newest = max((t for t in rows if t <= now), default=0)
    if now - newest > 2 * HOUR_MS:      # the row is saved with the time of now, so its funding must be of now too
        raise ValueError("the newest funding is old")
    days: dict[int, list[float]] = {}
    for t, v in rows.items():
        if t <= now:
            days.setdefault((now - t) // (24 * HOUR_MS), []).append(v)
    means = {d: sum(v) / len(v) for d, v in days.items() if d < DAYS and len(v) >= 20}
    before = [m for d, m in means.items() if d > 0]
    if 0 not in means or len(before) < MIN_DAYS:
        raise ValueError("too few funding hours")
    return means[0], round(100 * sum(m < means[0] - 1e-12 for m in before) / len(before))


def store(root: Path, now: dt.datetime, get: Ask = ask) -> bool:
    """One complete row for each clock hour."""
    t = int(now.timestamp() * 1000)
    if any(r["t"] // HOUR_MS == t // HOUR_MS for r in read_jsonl(root / FOLDER)):
        return False
    names, values = get({"type": "metaAndAssetCtxs"})
    btc = next(c for u, c in zip(names["universe"], values, strict=True) if u["name"] == "BTC")
    bets = number(btc["openInterest"])
    if bets <= 0:
        raise ValueError("no open interest")
    mean, rank = funding(t, get)
    path = root / FOLDER / f"{now:%Y-%m}.jsonl"
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as f:
        f.write(json.dumps({"schema": "cpx-market/1", "provider": "Hyperliquid", "t": t, "open_bets_btc": bets,
                            "funding_day": round(mean, 10), "funding_rank_pct": rank}, sort_keys=True, allow_nan=False) + "\n")
    return True


def cost_step(mean: float, rank: int) -> int:
    """-2 to 2: who pays more than normal, and is that rare?"""
    if mean > NORMAL and rank >= 70:
        return 2 if rank >= 90 else 1
    if mean < 0 and rank <= 30:
        return -2 if rank <= 10 else -1
    return 0


def card(root: Path, now: dt.datetime) -> dict[str, Any] | None:
    """The newest row in simple steps, or None if it is more than 2 hours old. `level` is None until there is a row of the day before."""
    t, rows = int(now.timestamp() * 1000), read_jsonl(root / FOLDER)
    last = max(rows, key=lambda r: r["t"], default=None)
    if not last or not 0 <= t - last["t"] <= 2 * HOUR_MS:
        return None
    day = last["t"] - 24 * HOUR_MS
    old = min((r for r in rows if abs(r["t"] - day) <= 2 * HOUR_MS), key=lambda r: abs(r["t"] - day), default=None)
    change = round((last["open_bets_btc"] / old["open_bets_btc"] - 1) * 100, 1) if old else None
    cost = cost_step(last["funding_day"], last["funding_rank_pct"])
    bets = None if change is None else 2 if change >= 10 else 1 if change >= 3 else 0
    options = [r for r in read_jsonl(root / "context/options") if 0 <= t - r["t"] <= 6 * HOUR_MS and r.get("opt_oi_puts_btc") and r.get("opt_oi_calls_btc")]
    best = max(options, key=lambda r: r["t"], default=None)
    return {"at": iso(last["t"]), "cost": cost, "cost_rank_pct": last["funding_rank_pct"], "bets_change_pct": change, "bets": bets,
            "level": None if bets is None else abs(cost) + bets,
            "calls_per_put": round(best["opt_oi_calls_btc"] / best["opt_oi_puts_btc"], 2) if best else None}
