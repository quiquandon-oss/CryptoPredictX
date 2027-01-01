"""Data for the new app pages (owner decision 71, 24 Dec 2026).

Runs after the report in each hourly run and adds one part, `page`, to `summary.json`. It reads the public ledger and
a few public sources. It makes no forecast and changes no stored record.

  prices     Bitcoin closes every 15 minutes, for the last 24 hours
  forecasts  Chronos and TimesFM: chances and range, for four origins: `latest`, `yesterday` (24 hours before, with the
             real result), `today` (the first of the latest origin's UTC day) and `recent` (2 hours before). The page draws the real price
             inside the ranges of `today` and `recent`.
  results    for each horizon: how often Chronos, TimesFM and the best simple model were right on the same origins,
             and one forecast per day, with each test model that stored one; `tests` has the same for the maths line and model 1,
             on their own origins
  updates    for each of the last 24 hours: is there a forecast?
  coins      price and 24-hour change of the other coins (Hyperliquid)
  etf        for each coin with ETFs: our own totals of finished weeks and finished months, from the private store (owner decision 91).
             Never a daily value, and never a week or month that still runs: the ledger keeps every version, so a running
             total would give away each day.
  trend      the 3-month Bitcoin trend of the day before, a test: `models.trend_card`
  bottom     ten signs of a Bitcoin bottom of the day before, not proven: `models.bottom_card`
  crowd      is the Bitcoin market crowded? A description of now: `models.crowd`
  more       for each other coin with its own forecasts: `prices`, `forecasts` and `results`, as for Bitcoin

    python -m models.page_data run <ledger> [<private ETF store>]
"""
from __future__ import annotations

import datetime as dt
import json
import math
import sys
from pathlib import Path
from typing import Any, Callable

from models.etf_features import daily_flows, days_digest, features, read_snapshots, visible_snapshot
from models.etf_model import ASSET_PATH
from models.challengers import CLASSES, HOUR_MS, INTERVAL_MS, iso, read_bars, read_jsonl
from models.free_sources import HYPERLIQUID, fetch
from models import crowd, fed_range, model_one, price_stats

try:
    from models import trend_card
except Exception as e:  # the trend is one card: it never stops the page (fault of 25 Dec 2026, 07:13 UTC)
    print(f"page data: the 3-month trend cannot start ({type(e).__name__})")
    trend_card = None

try:
    from models import bottom_card
except Exception as e:  # one card never stops the page
    print(f"page data: the bottom signs cannot start ({type(e).__name__})")
    bottom_card = None

SCHEMA = "cpx-page/1"
ASSET = "BTC"
COINS = ("ETH", "LINK", "HYPE", "SOL")
HORIZONS = ("1h", "4h", "24h")
AI = {"chronos": "C1-chronos3-tiny", "timesfm": "C2-timesfm2.5"}
SIMPLE = ("B0-always-neutral", "B1-class-prior", "B2-persistence")
TESTS = {"maths": price_stats.MODEL, "m1": model_one.MODEL}
DAILY_HOUR = 12                 # UTC. One forecast per day at a fixed hour: hourly forecasts for 24 hours overlap.
                                # Model 1 starts only at 00, 06, 12 and 18, so the hour must be one of these.
DAY_MS = 24 * HOUR_MS
RECENT_MS = 2 * HOUR_MS         # half of the 4-hour forecast
ETF_WEEKS, ETF_MONTHS = 8, 6
ETF_SETTLED = dt.timedelta(days=2)  # the money of a day is published on the next day
Key = tuple[int, str, str]      # origin, horizon, model


def move(log_return: float) -> float:
    """Log return to a change in %."""
    return round((math.exp(log_return) - 1) * 100, 2)


def call(forecast: dict[str, Any]) -> str:
    """The most likely class, as in the report. On a tie the last class counts."""
    return CLASSES[max(range(3), key=lambda i: (forecast["probs"][i], i))]


def digits(price: float) -> int:
    """Decimals that keep a small price exact enough: 8.0331, 69.115, 1582.4."""
    return 1 if price >= 1000 else 3 if price >= 10 else 4 if price >= 1 else 6


def forecast_part(forecasts: dict[Key, dict[str, Any]], bars: dict[int, float], origin: int) -> dict[str, Any] | None:
    if origin not in bars:
        return None
    price, models = bars[origin], {}
    for name, model in AI.items():
        rows = {h: forecasts.get((origin, h, model)) for h in HORIZONS}
        models[name] = {h: {"call": call(f), "probs": [round(p, 4) for p in f["probs"]], "move_pct": move(f["quantiles"][4]),
                            "prices": [round(price * math.exp(q), digits(price)) for q in f["quantiles"]]} for h, f in rows.items() if f}
    return {"origin_utc": iso(origin), "price": price, "models": models}


def add_maths(part: dict[str, Any] | None, forecasts: dict[Key, dict[str, Any]], bars: dict[int, float]) -> None:
    """The price model of decision 99 in the graph. It reads no price after the start of the forecast, so an older start
    gives the same line as on that day. It learned from Bitcoin only; the other coins use the same settings (decision 178).
    Its results stand apart (`tests_part`)."""
    if not part:
        return
    settings, origin, rows = json.loads(price_stats.SETTINGS.read_text()), int(dt.datetime.fromisoformat(part["origin_utc"].replace("Z", "+00:00")).timestamp() * 1000), {}
    for h in HORIZONS:
        base = forecasts.get((origin, h, price_stats.BASE_MODEL))
        if base:
            rows[h] = shown(part, price_stats.forecast(settings, bars, base))
    if rows:
        part["models"]["maths"] = rows


def shown(part: dict[str, Any], f: dict[str, Any]) -> dict[str, Any]:
    return {"call": call(f), "probs": [round(p, 4) for p in f["probs"]], "move_pct": move(f["quantiles"][4]),
            "prices": [round(part["price"] * math.exp(q), digits(part["price"])) for q in f["quantiles"]]}


def add_model_one(part: dict[str, Any] | None, forecasts: dict[Key, dict[str, Any]], bars: dict[int, float]) -> None:
    """The range of model 1 in the graph (decision 178): 24 hours only, for starts at 00, 06, 12 and 18 UTC as in its test.
    It was tested on Bitcoin only. Its results stand apart (`tests_part`)."""
    origin = int(dt.datetime.fromisoformat(part["origin_utc"].replace("Z", "+00:00")).timestamp() * 1000) if part else 1
    base = forecasts.get((origin, model_one.HORIZON, model_one.BASE_MODEL))
    if part and base and origin % model_one.STEP_MS == 0:
        part["models"]["m1"] = {model_one.HORIZON: shown(part, model_one.forecast(json.loads(model_one.SETTINGS.read_text()), bars, base))}


def add_decision(part: dict[str, Any] | None, forecasts: dict[Key, dict[str, Any]], bars: dict[int, float]) -> None:
    """The wider test range after a US central bank decision (decision 192): the 10% and the 90% price at the end of the
    forecast. Only a range that is stored in the ledger is shown, so only Bitcoin has one. It is not part of the results."""
    if not part:
        return
    origin = int(dt.datetime.fromisoformat(part["origin_utc"].replace("Z", "+00:00")).timestamp() * 1000)
    rows = {h: f for h in fed_range.FACTOR if (f := forecasts.get((origin, h, fed_range.MODEL)))}
    if rows:
        price = part["price"]
        part["decision"] = {"at": next(iter(rows.values()))["decision_utc"],
                            "ranges": {h: [round(price * math.exp(f["quantiles"][i]), digits(price)) for i in (0, 8)] for h, f in rows.items()}}


def yesterday_part(forecasts: dict[Key, dict[str, Any]], outcomes: dict[Key, dict[str, Any]], bars: dict[int, float],
                   origin: int) -> dict[str, Any] | None:
    """The forecast of 24 hours ago with its real result, or without `real` when the result is not in the ledger yet.
    The real result is the same for every model, so any model's outcome gives it."""
    part, result = forecast_part(forecasts, bars, origin), next((o for k, o in outcomes.items() if k[:2] == (origin, "24h")), None)
    return {**part, "real": {"result": result["label"], "move_pct": move(result["log_return"])}} if part and result else part


def results_part(forecasts: dict[Key, dict[str, Any]], outcomes: dict[Key, dict[str, Any]], horizon: str) -> dict[str, Any]:
    models = (*AI.values(), *SIMPLE)
    # A comparison is fair only on origins that every model has.
    origins = sorted(o for o in {k[0] for k in outcomes if k[1] == horizon}
                     if all((o, horizon, m) in outcomes and (o, horizon, m) in forecasts for m in models))

    def right(o: int, m: str) -> bool:
        return call(forecasts[o, horizon, m]) == outcomes[o, horizon, m]["label"]

    def inside(o: int) -> bool:
        q = forecasts[o, horizon, AI["chronos"]]["quantiles"]
        return q[0] <= outcomes[o, horizon, AI["chronos"]]["log_return"] <= q[8]

    days = []
    for o in origins:
        if o % DAY_MS == DAILY_HOUR * HOUR_MS:
            real = outcomes[o, horizon, AI["chronos"]]
            days.append({"origin_utc": iso(o), "real": real["label"], "real_pct": move(real["log_return"]), **{
                n: {"call": call(forecasts[o, horizon, m]), "move_pct": move(forecasts[o, horizon, m]["quantiles"][4]), "right": right(o, m)}
                for n, m in AI.items()},
                # A test model is in a day only with its own forecast and result. It changes no count above.
                **{n: {"call": call(forecasts[o, horizon, m]), "right": right(o, m)}
                   for n, m in TESTS.items() if (o, horizon, m) in forecasts and (o, horizon, m) in outcomes}})
    counts = {m: sum(right(o, m) for o in origins) for m in models}
    return {"checks": len(origins), "right": {**{n: counts[m] for n, m in AI.items()}, "simple": max(counts[m] for m in SIMPLE)},
            "in_range": sum(map(inside, origins)), "days_checked": len(days), "days": days[-7:]}


def tests_part(forecasts: dict[Key, dict[str, Any]], outcomes: dict[Key, dict[str, Any]], horizon: str) -> dict[str, Any]:
    """The test models beside Chronos and the best simple model, each on the origins that all of them have (owner decision 194,
    25 Dec 2026). Only rows of the ledger count. A model without forecasts for this horizon is not in the answer."""
    out: dict[str, Any] = {}
    for name, model in TESTS.items():
        made = {o: f for (o, h, m), f in forecasts.items() if h == horizon and m == model}
        if not made:
            continue
        models = (model, AI["chronos"], *SIMPLE)
        origins = [o for o in made if all((o, horizon, m) in outcomes and (o, horizon, m) in forecasts for m in models)]
        right = {m: sum(call(forecasts[o, horizon, m]) == outcomes[o, horizon, m]["label"] for o in origins) for m in models}

        def inside(m: str) -> int:
            q = {o: forecasts[o, horizon, m]["quantiles"] for o in origins}
            return sum(q[o][0] <= outcomes[o, horizon, m]["log_return"] <= q[o][8] for o in origins)

        out[name] = {"checks": len(origins), "days": len({o // DAY_MS for o in origins}), "first_utc": made[min(made)]["target_utc"],
                     "right": {"model": right[model], "chronos": right[AI["chronos"]], "simple": max(right[m] for m in SIMPLE)},
                     "in_range": {"model": inside(model), "chronos": inside(AI["chronos"])}}
    return out


def coins_part(body: Any) -> dict[str, dict[str, float]]:
    """A coin without two good prices is left out."""
    out = {}
    for u, c in zip(body[0]["universe"], body[1], strict=True):
        if u.get("name") in COINS:
            try:
                now, before = float(c["markPx"]), float(c["prevDayPx"])
            except (KeyError, TypeError, ValueError):
                continue
            if math.isfinite(now) and math.isfinite(before) and now > 0 and before > 0:
                out[u["name"]] = {"price": now, "change_24h_pct": round((now / before - 1) * 100, 2)}
    return out


def etf_periods(flows: list[tuple[dt.date, float]], seen: dt.date, monthly: bool) -> list[list[Any]]:
    """[first day, total in USD million] of each finished week (Monday to Sunday) or month, oldest first.
    `seen` is the day of the data. A holiday has no value: one missing weekday in a week, or two in a month, is normal.
    With more missing days the total can be wrong, so the period is left out. A period that starts before the data does
    is left out too: its missing days are not holidays."""
    values, out = dict(flows), []
    first = {d.replace(day=1) if monthly else d - dt.timedelta(days=d.weekday()) for d in values}
    for start in sorted(first):
        after = (start + dt.timedelta(days=32)).replace(day=1) if monthly else start + dt.timedelta(days=7)
        days = [start + dt.timedelta(days=i) for i in range((after - start).days)]
        missing = sum(d.weekday() < 5 and d not in values for d in days)
        covered = min(values) <= next(d for d in days if d.weekday() < 5)
        if covered and days[-1] + ETF_SETTLED <= seen and missing <= (2 if monthly else 1):
            out.append([start.isoformat(), round(sum(values.get(d, 0.0) for d in days), 1)])
    return out[-(ETF_MONTHS if monthly else ETF_WEEKS):]


def stored_flows(snapshots: list[dict[str, Any]], asset_path: str, now: dt.datetime) -> list[tuple[dt.date, float]]:
    """The days of all stored reads of one coin; a newer read replaces the value of a day. One read holds only about 30 days,
    so a month can be complete only with older reads. A read with a wrong checksum, or from after `now`, is left out."""
    reads = []
    for s in snapshots:
        if s.get("asset_path") != asset_path:
            continue
        try:
            seen = dt.datetime.fromisoformat(s["first_seen_utc"].replace("Z", "+00:00"))
            if seen <= now and s.get("days_sha256") == days_digest(s):
                reads.append((seen, dict(daily_flows(s, seen))))
        except Exception:  # one bad old read never stops the coin
            continue
    merged: dict[dt.date, float] = {}
    for _, days in sorted(reads, key=lambda r: r[0]):
        merged.update(days)
    return sorted(merged.items())


def etf_part(research: Path, now: dt.datetime) -> dict[str, Any]:
    """The same checks as the ETF model: a store with a wrong checksum gives nothing. A log line never has a value."""
    out = {}
    snapshots = read_snapshots(research / "etf" / "raw")
    for coin in (ASSET, *COINS):
        try:
            status = features(snapshots, ASSET_PATH[coin], int(now.timestamp() * 1000))["status"]
            if status != "OK":
                print(f"page data: no {coin} ETF totals ({status})")
                continue
            snapshot = visible_snapshot(snapshots, ASSET_PATH[coin], now)
            seen = min(now, dt.datetime.fromisoformat(snapshot["first_seen_utc"].replace("Z", "+00:00"))).astimezone(dt.timezone.utc).date()
            flows = stored_flows(snapshots, ASSET_PATH[coin], now)
            weeks, months = etf_periods(flows, seen, False), etf_periods(flows, seen, True)
            if weeks or months:
                out[coin] = {"weeks": weeks, "months": months}
        except Exception as e:  # one coin never stops another coin
            print(f"page data: no {coin} ETF totals ({type(e).__name__})")
    return out


def read_coins() -> Any:
    return json.loads(fetch(HYPERLIQUID, {"type": "metaAndAssetCtxs"}))


def asset_part(root: Path, asset: str) -> tuple[dict[str, Any], set[int]]:
    """Prices, forecasts and results of one coin from the ledger, and all its forecast origins."""
    bars = read_bars(root, asset)
    forecasts = {(f["origin_ms"], f["horizon"], f["model"]): f for f in read_jsonl(root / "forecasts" / asset)}
    # A later record replaces an earlier one, so take the newest first and only then drop those without a result.
    newest = {(o["origin_ms"], o["horizon"], o["model"]): o for o in read_jsonl(root / "outcomes" / asset)}
    outcomes = {k: o for k, o in newest.items() if o["status"] == "RESOLVED"}
    issued = {k[0] for k in forecasts}
    last, end = max(issued), max(bars)
    first = min((k[0] for k in forecasts if k[0] >= last // DAY_MS * DAY_MS and k[1:] == ("24h", AI["chronos"])), default=last)
    before = (last - DAY_MS) // model_one.STEP_MS * model_one.STEP_MS      # the start of "yesterday": Model 1 has one every 6 hours
    parts = {"latest": forecast_part(forecasts, bars, last), "yesterday": yesterday_part(forecasts, outcomes, bars, before),
             "today": forecast_part(forecasts, bars, first), "recent": forecast_part(forecasts, bars, last - RECENT_MS)}
    for add in (add_maths, add_model_one, add_decision):
        for name, part in parts.items():
            try:
                add(part, forecasts, bars)
            except Exception as e:  # a test line never stops the page
                print(f"page data: {asset} {add.__name__} left out for {name} ({type(e).__name__})")
    return {"prices": [[t, bars[t]] for t in range(min(end - DAY_MS, before), end + 1, INTERVAL_MS) if t in bars],
            "forecasts": parts,
            "results": {h: {**results_part(forecasts, outcomes, h), **({"tests": t} if (t := tests_part(forecasts, outcomes, h)) else {})}
                        for h in HORIZONS}}, issued


def build(root: Path, now: dt.datetime, coins: Callable[[], Any] = read_coins, research: Path | None = None) -> dict[str, Any]:
    main, issued = asset_part(root, ASSET)
    try:
        prices = coins_part(coins())
    except Exception as e:  # the coin prices never stop the Bitcoin part
        print(f"page data: no coin prices ({type(e).__name__})")
        prices = {}
    more = {}
    for coin in COINS:
        if (root / "forecasts" / coin).is_dir():
            try:
                more[coin] = asset_part(root, coin)[0]
            except Exception as e:  # one coin never stops Bitcoin or another coin
                print(f"page data: {coin} left out ({type(e).__name__})")
    etf = {}
    try:
        etf = etf_part(research, now) if research else {}
    except Exception as e:  # the ETF totals never stop the page
        print(f"page data: no ETF totals ({type(e).__name__})")
    try:
        now_trend = trend_card.current(root, now)
    except Exception as e:  # the trend never stops the page
        print(f"page data: no 3-month trend ({type(e).__name__})")
        now_trend = None
    try:
        now_bottom = bottom_card.current(root, now)
    except Exception as e:  # one card never stops the page
        print(f"page data: no bottom signs ({type(e).__name__})")
        now_bottom = None
    try:
        now_crowd = crowd.card(root, now)
    except Exception as e:  # one card never stops the page
        print(f"page data: no crowd card ({type(e).__name__})")
        now_crowd = None
    this_hour = int(now.timestamp() * 1000) // HOUR_MS * HOUR_MS
    return {"schema": SCHEMA, "generated_at": now.strftime("%Y-%m-%dT%H:%M:%SZ"), **main,
            "updates": [this_hour - i * HOUR_MS in issued for i in range(23, -1, -1)],
            "coins": prices, "etf": etf, "trend": now_trend, "bottom": now_bottom, "crowd": now_crowd, "more": more}


def run(root: Path, now: dt.datetime, coins: Callable[[], Any] = read_coins, research: Path | None = None,
        market: crowd.Ask | None = None) -> dict[str, Any]:
    try:
        if market:
            crowd.store(root, now, market)
    except Exception as e:  # the row of this hour is missing: the page still comes
        print(f"page data: no market row ({type(e).__name__})")
    path = root / "summary.json"
    summary = json.loads(path.read_text())
    page = build(root, now, coins, research)
    path.write_text(json.dumps({**summary, "page": page}, ensure_ascii=False, indent=2, allow_nan=False) + "\n")
    print(f"page data: {len(page['prices'])} prices, {page['results']['24h']['checks']} checks of 24 hours, coins {sorted(page['coins'])}, "
          f"coin forecasts {sorted(page['more'])}, ETF totals {sorted(page['etf'])}")
    return page


if __name__ == "__main__":
    if len(sys.argv) not in (3, 4) or sys.argv[1] != "run":
        sys.exit("usage: python -m models.page_data run <ledger> [<private ETF store>]")
    run(Path(sys.argv[2]), dt.datetime.now(dt.timezone.utc).replace(microsecond=0),
        research=Path(sys.argv[3]) if len(sys.argv) == 4 else None, market=crowd.ask)
