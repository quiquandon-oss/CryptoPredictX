"""Three free signals from Bitcoin market data, without a key.

Owner decisions 36 and 54, 24 Dec 2026. Each one is read like a V1/V2 source and starts at weight 0: only the daily
history test in `models.source_weights` can give it a weight.

  btc_volume, btc_volatility   Hyperliquid 1-hour bars: the 24 finished bars before each hour
  btc_share                    Bitcoin price against the total market size, both from V1

Nothing here looks ahead: only finished bars are used, and a value counts from the end of its last bar.
Raw values stay in memory: only ids, statuses, times and weights reach the public ledger.
"""
from __future__ import annotations

import json
import math
import time
import urllib.error
import urllib.request
from typing import Any, Callable

from models.raw_sources import DAY, FREE_SIGNALS, HOUR, ApiError, Row

HYPERLIQUID = "https://api.hyperliquid.xyz/info"
ABOUT = {"btc_volume": ("Hyperliquid", "Market"), "btc_volatility": ("Hyperliquid", "Market"),
         "btc_share": ("Hyperliquid + CoinGecko", "Market")}
STATUS_PERIOD = 2 * DAY       # enough for the newest value; the status needs no history
PRICE_AGE = 2 * HOUR


def fetch(url: str, body: dict[str, Any] | None = None, opener: Callable[..., Any] = urllib.request.urlopen,
          sleep: Callable[[float], None] = time.sleep) -> str:
    """Two short tries: a slow provider must not use up the time of the hourly run."""
    why = "no answer"
    for attempt in range(2):
        data = None if body is None else json.dumps(body).encode()
        request = urllib.request.Request(url, data=data, headers={"User-Agent": "cryptopredictx", "Content-Type": "application/json"})
        try:
            with opener(request, timeout=12) as r:
                return r.read().decode("utf-8")
        except urllib.error.HTTPError as e:
            why = f"HTTP {e.code}"
            if e.code not in (429, 500, 502, 503, 504):
                break
        except (urllib.error.URLError, TimeoutError, OSError, ValueError):
            why = "no answer"
        if attempt == 0:
            sleep(2)
    raise ApiError(f"provider could not be read: {why}")


def row(t: int, observed: int, value: float) -> Row:
    return {"t": t, "observed_at": observed, "values": {"value": value}}


def bars_24h(bars: list[dict[str, Any]], what: str) -> list[Row]:
    """One value at the end of each hour from the 24 finished bars before it. A missing bar gives no value."""
    clean = sorted({int(b["t"]): (float(b["c"]), float(b["v"])) for b in bars}.items())
    out = []
    for i in range(24, len(clean)):
        if clean[i][0] - clean[i - 24][0] != 24 * HOUR:
            continue
        part = [x for _, x in clean[i - 24:i + 1]]
        if what == "btc_volume":
            x = sum(v for _, v in part[1:])
        else:
            x = math.sqrt(sum(math.log(b[0] / a[0]) ** 2 for a, b in zip(part, part[1:])))
        if x > 0:
            end = clean[i][0] + HOUR
            out.append(row(end, end, x))
    return out


def share(prices: list[Row], sizes: list[Row]) -> list[Row]:
    """Bitcoin price for each dollar of total market size. The number of coins hardly changes, so this follows Bitcoin's share."""
    prices, out, i = sorted(prices, key=lambda r: r["t"]), [], 0
    for s in sorted(sizes, key=lambda r: r["t"]):
        while i < len(prices) and prices[i]["t"] <= s["t"]:
            i += 1
        price, size = (prices[i - 1]["values"].get("price") if i else None), s["values"].get("total_market_cap_usd")
        if price and size and s["t"] - prices[i - 1]["t"] <= PRICE_AGE:
            out.append(row(s["t"], s["observed_at"], float(price) / float(size)))
    return out


class WithFree:
    """The raw source API with the free sources added. A provider that fails is not asked again in the same run."""

    def __init__(self, api: Any, clock: Callable[[], int] = lambda: int(time.time() * 1000), get: Callable[..., str] = fetch):
        self.api, self.clock, self.get = api, clock, get
        self.failed: dict[str, str] = {}
        self.kept: dict[tuple[str, int, int], list[Row]] = {}

    def ask(self, provider: str, url: str, body: dict[str, Any] | None = None) -> str:
        if provider in self.failed:
            raise ApiError(self.failed[provider])
        try:
            return self.get(url, body)
        except ApiError as e:
            self.failed[provider] = str(e)
            raise

    def read(self, source: str, start: int, end: int) -> list[Row]:
        if source == "btc_share":
            return share(self.history("btc", start, end), self.history("global", start, end))
        request = {"type": "candleSnapshot", "req": {"coin": "BTC", "interval": "1h", "startTime": start - 25 * HOUR, "endTime": end}}
        bars = json.loads(self.ask("Hyperliquid", HYPERLIQUID, request))
        return bars_24h([b for b in bars if int(b["t"]) + HOUR <= end], source)

    def history(self, source: str, start: int, end: int) -> list[Row]:
        if source not in FREE_SIGNALS and source not in ("btc", "global"):
            return self.api.history(source, start, end)
        key = (source, start, end)
        if key not in self.kept:
            if source in FREE_SIGNALS:
                try:
                    rows = self.read(source, start, end)
                except (ValueError, KeyError, TypeError, AttributeError):
                    raise ApiError("provider gave an unexpected answer") from None
                self.kept[key] = sorted((r for r in rows if start <= r["t"] <= end), key=lambda r: r["t"])
            else:
                self.kept[key] = self.api.history(source, start, end)
        return self.kept[key]

    def latest(self) -> list[dict[str, Any]]:
        out, now = list(self.api.latest()), self.clock()
        for source, (provider, group) in ABOUT.items():
            s = {"id": source, "provider": provider, "group": group, "status": "stale", "reason": "", "observed_at": None}
            try:
                rows = self.history(source, now - STATUS_PERIOD, now)
                if rows:
                    s["observed_at"] = rows[-1]["observed_at"]
                if rows and now - rows[-1]["t"] <= FREE_SIGNALS[source][3]:
                    s["status"] = "ok"
                else:
                    s["reason"] = "Provider data is too old"
            except ApiError as e:
                s["reason"] = str(e)
            out.append(s)
        return out
