"""Bitcoin options, read each hour: expected 30-day volatility, and open puts against open calls.

Owner decision 36, 24 Dec 2026. Deribit refuses the V1 Worker since 4 Dec and has switched off its volatility index
call. Its option list still has the same information, so this file calculates it:

  deribit_dvol     expected volatility in % a year for the next 30 days, from the at-the-money options.
                   OKX is the second provider when Deribit fails: for the source status only, never in the
                   history that is tested or used by a model. It is not the Deribit index itself: that one also
                   uses options far from the price.
  deribit_options  open puts and open calls in BTC (Deribit only)

One row an hour goes to `context/options/<YYYY-MM>.jsonl` in the ledger. `WithOptions` adds these rows to the raw source
API, so the daily assessment, S1 and the source status use them like any other source.

    python -m models.options run <ledger>
"""
from __future__ import annotations

import datetime as dt
import json
import math
import re
import sys
import time
import urllib.error
import urllib.request
from collections import defaultdict
from pathlib import Path
from typing import Any, Callable

from models.raw_sources import HOUR, Api, Row

DAY_MS = 24 * HOUR
DERIBIT = "https://www.deribit.com/api/v2/public/get_book_summary_by_currency?currency=BTC&kind=option"
OKX = "https://www.okx.com/api/v5/public/opt-summary?uly=BTC-USD"
TARGET_DAYS, MIN_DAYS = 30.0, 1.0
MONTHS = {m: i + 1 for i, m in enumerate("JAN FEB MAR APR MAY JUN JUL AUG SEP OCT NOV DEC".split())}
# id: (hours until stale, rows' field names)
MAX_AGE = {"deribit_dvol": 3 * HOUR, "deribit_options": 6 * HOUR}
Quote = tuple[int, float, float, float]        # expiry ms, strike, forward price, volatility in % a year


class Failed(RuntimeError):
    """Fixed text only: never a response body."""


def fetch(url: str, opener: Callable[..., Any] = urllib.request.urlopen, sleep: Callable[[float], None] = time.sleep) -> Any:
    for attempt in range(3):
        try:
            with opener(urllib.request.Request(url, headers={"User-Agent": "cryptopredictx"}), timeout=30) as r:
                return json.loads(r.read().decode("utf-8"))
        except urllib.error.HTTPError as e:
            why = f"HTTP {e.code}"
            if e.code not in (429, 500, 502, 503, 504):
                break
        except (urllib.error.URLError, TimeoutError, OSError, ValueError):
            why = "no answer"
        if attempt < 2:
            sleep(5)
    raise Failed(why)


def number(x: Any) -> float | None:
    try:
        v = float(x)
    except (TypeError, ValueError):
        return None
    return v if math.isfinite(v) else None


def expiry(year: int, month: int, day: int) -> int:
    """Both exchanges end their options at 08:00 UTC."""
    return int(dt.datetime(2000 + year, month, day, 8, tzinfo=dt.timezone.utc).timestamp() * 1000)


def deribit(body: Any) -> tuple[list[Quote], float, float]:
    """Quotes, open puts and open calls in BTC."""
    quotes, puts, calls, seen = [], 0.0, 0.0, 0
    for r in body.get("result") or []:
        m = re.fullmatch(r"BTC-(\d{1,2})([A-Z]{3})(\d{2})-(\d+)-([CP])", str(r.get("instrument_name")))
        if not m or m[2] not in MONTHS:
            continue
        oi = number(r.get("open_interest"))
        if oi is not None and oi >= 0:
            seen += 1
            puts, calls = puts + oi * (m[5] == "P"), calls + oi * (m[5] == "C")
        iv, forward = number(r.get("mark_iv")), number(r.get("underlying_price"))
        if iv and forward and iv > 0 and forward > 0:
            quotes.append((expiry(int(m[3]), MONTHS[m[2]], int(m[1])), float(m[4]), forward, iv))
    if seen < 50 or puts <= 0 or calls <= 0:
        raise Failed("incomplete option list")
    return quotes, puts, calls


def okx(body: Any) -> list[Quote]:
    quotes = []
    for r in body.get("data") or []:
        m = re.fullmatch(r"BTC-USD(?:_UM)?-(\d{2})(\d{2})(\d{2})-(\d+)-[CP]", str(r.get("instId")))
        iv, forward = number(r.get("markVol")), number(r.get("fwdPx"))
        if m and iv and forward and iv > 0 and forward > 0:
            quotes.append((expiry(int(m[1]), int(m[2]), int(m[3])), float(m[4]), forward, 100 * iv))
    return quotes


def at_the_money(quotes: list[Quote]) -> float | None:
    """Volatility at the forward price of one expiry: a straight line between the strikes below and above it."""
    forward = sorted(q[2] for q in quotes)[len(quotes) // 2]
    by: dict[float, list[float]] = defaultdict(list)
    for _, strike, _, iv in quotes:
        by[strike].append(iv)
    points = sorted((k, sum(v) / len(v)) for k, v in by.items())
    low, high = [p for p in points if p[0] <= forward], [p for p in points if p[0] >= forward]
    if not low or not high:
        return None
    (k0, v0), (k1, v1) = low[-1], high[0]
    if k1 / k0 > 1.2:                      # the strikes are too far apart to say anything about the forward price
        return None
    return v0 if k0 == k1 else v0 + (v1 - v0) * (forward - k0) / (k1 - k0)


def expected_volatility(quotes: list[Quote], now: int) -> float:
    """At-the-money volatility for 30 days: a straight line in total variance between the two expiries around it."""
    by: dict[int, list[Quote]] = defaultdict(list)
    for q in quotes:
        by[q[0]].append(q)
    points = []
    for end, group in sorted(by.items()):
        days = (end - now) / DAY_MS
        iv = at_the_money(group) if days >= MIN_DAYS else None
        if iv is not None:
            points.append((days, iv * iv * days))
    before, after = [p for p in points if p[0] <= TARGET_DAYS], [p for p in points if p[0] >= TARGET_DAYS]
    if not before or not after:
        raise Failed("no expiries around 30 days")
    (d0, w0), (d1, w1) = before[-1], after[0]
    w = w0 if d0 == d1 else w0 + (w1 - w0) * (TARGET_DAYS - d0) / (d1 - d0)
    out = math.sqrt(w / TARGET_DAYS) if w > 0 else math.nan
    if not 5 <= out <= 400:
        raise Failed("volatility out of range")
    return out


def collect(now: int, get: Callable[[str], Any] = fetch) -> dict[str, Any]:
    """One hourly row. A part that failed is absent and its reason is in `errors`."""
    row: dict[str, Any] = {"schema": "cpx-options/1", "t": now, "errors": {}}
    try:
        quotes, puts, calls = deribit(get(DERIBIT))
        row.update(opt_oi_puts_btc=round(puts, 1), opt_oi_calls_btc=round(calls, 1))
        row.update(value=round(expected_volatility(quotes, now), 3), provider="Deribit")
    except Exception as e:
        row["errors"]["Deribit"] = str(e) if isinstance(e, Failed) else type(e).__name__
        try:
            row.update(value=round(expected_volatility(okx(get(OKX)), now), 3), provider="OKX")
        except Exception as e2:
            row["errors"]["OKX"] = str(e2) if isinstance(e2, Failed) else type(e2).__name__
    return row


def stored(ledger: Path) -> list[dict[str, Any]]:
    return [json.loads(x) for f in sorted((ledger / "context/options").glob("*.jsonl")) for x in f.read_text(encoding="utf-8").splitlines() if x]


def run(ledger: Path, now: int, get: Callable[[str], Any] = fetch) -> dict[str, Any] | None:
    """At most one complete row for each clock hour; a failed part is tried again by the next run."""
    if any(r["t"] // HOUR == now // HOUR and not r["errors"] for r in stored(ledger)):
        return None
    row = collect(now, get)
    path = ledger / "context/options" / f"{dt.datetime.fromtimestamp(now / 1000, dt.timezone.utc):%Y-%m}.jsonl"
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as f:
        f.write(json.dumps(row, sort_keys=True, allow_nan=False) + "\n")
    return row


FIELDS = {"deribit_dvol": ("value",), "deribit_options": ("opt_oi_puts_btc", "opt_oi_calls_btc")}


class WithOptions:
    """The raw source API, with the two option sources continued from the ledger."""

    def __init__(self, api: Api, ledger: Path, clock: Callable[[], int] = lambda: int(time.time() * 1000)):
        self.api, self.rows, self.clock = api, stored(ledger), clock

    def own(self, source: str, provider: str | None = None) -> list[Row]:
        """`provider`: only volatility values of this provider. Puts and calls always come from Deribit."""
        keys = FIELDS[source]
        return [{"t": r["t"], "observed_at": r["t"], "values": {k: r[k] for k in keys}} for r in self.rows
                if all(k in r for k in keys) and (provider is None or source != "deribit_dvol" or r.get("provider") == provider)]

    def history(self, source: str, start: int, end: int) -> list[Row]:
        """One provider and one method at a time. OKX rows stay out: a change from Deribit to OKX is not a market move.

        From our first row on, only our rows count, also when V1 can read Deribit again. V1 stopped on 4 Dec and our rows
        start on 24 Dec, so no 24-hour change goes from the old series to the new one.
        """
        rows, own = self.api.history(source, start, end), self.own(source, "Deribit") if source in FIELDS else []
        return [r for r in rows if r["t"] < own[0]["t"]] + [r for r in own if start <= r["t"] <= end] if own else rows

    def latest(self) -> list[dict[str, Any]]:
        out = []
        for s in self.api.latest():
            own = self.own(s["id"]) if s["id"] in FIELDS else []
            if own and own[-1]["t"] > (s.get("observed_at") or 0):
                last = own[-1]
                fresh = self.clock() - last["t"] <= MAX_AGE[s["id"]]
                provider = next(r.get("provider") for r in reversed(self.rows) if r["t"] == last["t"]) if s["id"] == "deribit_dvol" else "Deribit"
                s = {**s, "provider": provider, "status": "ok" if fresh else "stale", "reason": "" if fresh else "Provider data is too old",
                     "observed_at": last["t"], "values": last["values"]}
            out.append(s)
        return out


if __name__ == "__main__":
    if len(sys.argv) != 3 or sys.argv[1] != "run":
        sys.exit("usage: python -m models.options run <ledger>")
    result = run(Path(sys.argv[2]), int(time.time() * 1000))
    print("options: already stored for this hour" if result is None else
          f"options: provider={result.get('provider')} volatility={'yes' if 'value' in result else 'no'} "
          f"put/call={'yes' if 'opt_oi_puts_btc' in result else 'no'} errors={result['errors']}")
