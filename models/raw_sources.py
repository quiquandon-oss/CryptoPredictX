"""Raw V1/V2 sources for CryptoPredict X (owner decision, 24 Dec 2026).

Reads every source raw from the V1 context API (`/v1/context/raw`), as the provider gave it, before
any V1/V2 score. This file turns each source into ONE number over time (its signal). It gives no
source an importance: `models.source_weights` measures that every day.

Every row has `t`, the first time the value was usable. A signal at time T uses only rows with t <= T.
Raw values stay in memory: only ids, statuses and times are written to the public ledger.

Env: CPX_RAW_BASE_URL, CPX_RAW_TOKEN.
"""
from __future__ import annotations

import bisect
import json
import math
import os
import re
import time
import urllib.error
import urllib.request
from typing import Any, Callable

HOUR = 3_600_000
DAY = 24 * HOUR
PAUSE_S = 1.2          # the API allows 60 calls a minute
MAX_PAGES = 40
Row = dict[str, Any]

# Tone of a headline: +1, -1 or 0. Small on purpose; the daily assessment decides if it is worth anything.
UP = set("surge surges rally rallies soar soars jump jumps gain gains rise rises record approval approves approved adoption inflow inflows "
         "upgrade recovery recovers rebound rebounds ceasefire peace dovish stimulus bullish breakthrough buys".split())
DOWN = set("crash crashes plunge plunges slump slumps drop drops fall falls falling decline declines selloff fear fears panic ban bans hack "
           "hacked exploit lawsuit sues charges charged fraud sanction sanctions war attack attacks recession inflation bankruptcy "
           "liquidation liquidations outflow outflows tariff tariffs crackdown hawkish bearish escalation theft".split())


def tone(titles: list[str]) -> float | None:
    if not titles:
        return None
    total = 0
    for title in titles:
        words = set(re.findall(r"[a-z]+", str(title).lower()))
        score = len(words & UP) - len(words & DOWN)
        total += (score > 0) - (score < 0)
    return total / len(titles)


def _get(v: Any, *path: str) -> float | None:
    for key in path:
        v = v.get(key) if isinstance(v, dict) else None
    return float(v) if isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v) else None


def _mean_funding(coins: list[str]) -> Callable[[Row], float | None]:
    def value(v: Row) -> float | None:
        xs = [_get(v, c, "funding") for c in coins]
        return None if any(x is None for x in xs) else sum(xs) / len(xs)
    return value


def _log_index(symbols: list[str]) -> Callable[[Row], float | None]:
    """Mean log price. All symbols must be there: a missing one would look like a market move."""
    def value(v: Row) -> float | None:
        xs = [_get(v, s, "price") for s in symbols]
        return None if any(x is None or x <= 0 for x in xs) else sum(map(math.log, xs)) / len(xs)
    return value


def _log(*path: str) -> Callable[[Row], float | None]:
    return lambda v: math.log(x) if (x := _get(v, *path)) and x > 0 else None


def _liquidations(v: Row) -> float | None:
    longs, shorts = _get(v, "liq_long_usd"), _get(v, "liq_short_usd")
    return None if longs is None or shorts is None else longs - shorts


def _put_call(v: Row) -> float | None:
    puts, calls = _get(v, "opt_oi_puts_btc"), _get(v, "opt_oi_calls_btc")
    return puts / calls if puts is not None and calls else None


def _foufi(v: Row) -> float | None:
    """Foufi's own up/down opinion on Bitcoin (-2..2), else his overall opinion."""
    btc = _get(v, "coin_scores", "BTC")
    return btc if btc is not None else {"bullish": 1.0, "neutral": 0.0, "bearish": -1.0}.get(v.get("opinion"))


def _titles(v: Row) -> float | None:
    return tone(v.get("titles") or [])


NINE = ["NVDA", "AVGO", "AAPL", "MSFT", "GOOGL", "AMZN", "META", "TSLA", "SPCX"]
# id: (number in one row, how rows become the signal, window, oldest usable row)
#   level  = the last value        change = last value minus the value one window earlier
#   mean   = mean of the rows inside the window
SIGNALS: dict[str, tuple[Callable[[Row], float | None], str, int, int]] = {
    "funding": (_mean_funding(["BTC", "ETH"]), "mean", DAY, 4 * HOUR),
    "longshort": (_mean_funding(["BTC", "ETH", "HYPE", "SOL", "LINK"]), "mean", DAY, 4 * HOUR),
    "hypefunding": (_mean_funding(["HYPE"]), "mean", DAY, 4 * HOUR),
    "open_interest": (_log("open_interest"), "change", DAY, 4 * HOUR),
    "okx_liquidations": (_liquidations, "mean", DAY, 9 * HOUR),
    "deribit_dvol": (_log("value"), "change", DAY, 4 * HOUR),
    "deribit_options": (_put_call, "level", 0, 9 * HOUR),
    "oil": (_log("price"), "change", DAY, 4 * HOUR),
    "usd": (_log("price"), "change", DAY, 4 * HOUR),
    "gold": (_log("price"), "change", DAY, 4 * HOUR),
    "yield10y": (lambda v: _get(v, "value"), "change", 5 * DAY, 6 * DAY),
    "yield2y": (lambda v: _get(v, "value"), "change", 5 * DAY, 6 * DAY),
    "nasdaq": (_log("value"), "change", 5 * DAY, 6 * DAY),
    "sp500": (_log("value"), "change", 5 * DAY, 6 * DAY),
    "ninemag": (_log_index(NINE), "change", 5 * DAY, 5 * DAY),
    "strc": (_log_index(["STRC"]), "change", 5 * DAY, 5 * DAY),
    "global": (_log("total_market_cap_usd"), "change", DAY, 8 * HOUR),
    "onchain": (lambda v: _get(v, "difficultyChange"), "level", 0, 8 * HOUR),
    "usdt_supply": (_log("value"), "change", DAY, 4 * HOUR),
    "fng": (lambda v: _get(v, "value"), "level", 0, 36 * HOUR),
    "foufi": (_foufi, "mean", 2 * DAY, 2 * DAY),
    **{k: (_titles, "mean", DAY, 8 * HOUR) for k in ("cryptonews", "macrogeo", "geopolitics", "regulatory")},
    **{k: (_titles, "mean", DAY, DAY) for k in ("decrypt", "cryptoslate")},
    **{k: (_titles, "mean", 3 * DAY, 3 * DAY) for k in ("sec_press", "cftc_press", "fed_press", "ecb_press")},
}


class Signal:
    """One source over time. `at(T)` never reads a row that was not usable at T."""

    def __init__(self, source: str, rows: list[Row]):
        value, self.how, self.window, self.max_age = SIGNALS[source]
        seen: dict[Any, tuple[int, float]] = {}
        for r in rows:
            x = value(r.get("values") or {})
            if x is not None:
                # Same observation served twice (window edge): keep the first time it was usable.
                key = (r["observed_at"], json.dumps(r["values"], sort_keys=True))
                if key not in seen or r["t"] < seen[key][0]:
                    seen[key] = (r["t"], x)
        pts = sorted(seen.values())
        self.t, self.x = [p[0] for p in pts], [p[1] for p in pts]

    def at(self, when: int) -> float | None:
        i = bisect.bisect_right(self.t, when)
        if i == 0 or when - self.t[i - 1] > self.max_age:
            return None
        if self.how == "level":
            return self.x[i - 1]
        j = bisect.bisect_right(self.t, when - self.window)
        if self.how == "mean":
            return sum(self.x[j:i]) / (i - j) if i > j else None
        if j == 0 or (when - self.window) - self.t[j - 1] > self.max_age:
            return None
        return self.x[i - 1] - self.x[j - 1]


class ApiError(RuntimeError):
    """Fixed text only: never a URL, a token or a response body."""


class Api:
    def __init__(self, base: str, token: str, opener: Callable[..., Any] = urllib.request.urlopen, sleep=time.sleep):
        if not base.startswith("https://") or len(token) < 32:
            raise ApiError("raw source API is not configured")
        self.base, self.token, self.opener, self.sleep = base.rstrip("/"), token, opener, sleep

    @classmethod
    def from_env(cls) -> "Api":
        return cls(os.environ.get("CPX_RAW_BASE_URL", ""), os.environ.get("CPX_RAW_TOKEN", ""))

    def get(self, path: str) -> dict[str, Any]:
        for attempt in range(3):
            self.sleep(PAUSE_S)
            req = urllib.request.Request(self.base + path, headers={"Authorization": "Bearer " + self.token, "User-Agent": "cryptopredictx"})
            try:
                with self.opener(req, timeout=40) as res:
                    body = json.loads(res.read().decode("utf-8"))
                if body.get("ok") is True and body.get("schema_version") == "context-api-v1":
                    return body
                raise ApiError("raw source API gave an unexpected answer")
            except urllib.error.HTTPError as e:
                if e.code in (429, 502, 503, 504) and attempt < 2:
                    self.sleep(20)
                    continue
                raise ApiError(f"raw source API answered HTTP {e.code}") from None
            except (urllib.error.URLError, TimeoutError, OSError, ValueError):
                if attempt < 2:
                    self.sleep(5)
                    continue
                raise ApiError("raw source API could not be read") from None
        raise ApiError("raw source API could not be read")

    def latest(self) -> list[dict[str, Any]]:
        return self.get("/v1/context/raw")["sources"]

    def history(self, source: str, start: int, end: int) -> list[Row]:
        rows: list[Row] = []
        for _ in range(MAX_PAGES):
            page = self.get(f"/v1/context/raw/{source}/history?from={start}&to={end}")
            rows += page["rows"]
            if page.get("next") is None:
                return rows
            if page["next"] <= start:
                break
            start = page["next"]
        raise ApiError("raw source history did not end")
