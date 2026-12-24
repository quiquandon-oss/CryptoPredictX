"""Daily assessment of the raw sources, and the forecast model that uses it (owner decision, 24 Dec 2026).

Two parts, both run inside the hourly collect job:

  assess    Once per UTC day, BEFORE any forecast of that day uses the sources. Each source is tested on its
            own history: would it have helped to forecast the next 24 h of Bitcoin? The result is one weight
            per source, appended to `features/source-weights/BTC/<YYYY-MM>.jsonl`.
  forecast  Each hour. S1 starts from the B1 class-prior forecast and moves probability between UP and DOWN by
            the weighted sources. A source with weight 0, or one that is stale now, has no effect.

How a weight is made (nothing here looks ahead):
  1. signal z: distance of the source from its own last 30 days, limited to -3..3.
  2. target y: Bitcoin return over the next 24 h, in units of its usual 24 h move.
  3. walk-forward, every 6 h: the link between z and y is learned ONLY from forecasts already finished at that
     time, then used on the next one. This gives forecasts the source could really have made.
  4. skill = Pearson correlation of those forecasts with what happened. Its p-value is one-sided and allows for
     overlapping targets (Newey-West by real time distance, so gaps are safe) and for a short history (Student t).
  5. many sources are tested, so a source passes only if it survives Benjamini-Hochberg at FALSE_RATE over all
     sources tested that day. When no source helps, the chance that any passes that day is about FALSE_RATE.
  6. weight of a source that passes = its skill, scaled to a sum of 1; one source never has more than MAX_WEIGHT.
All limits are fixed before use. `scripts/source_weights_noise_check.py` measures how often useless sources pass,
also when the test is repeated every day (24 Dec 2026: any useless source passes on 0.5% of days, and at least once
in 30 days in 4% of cases; also when sources miss many origins). S1 limits the damage: it moves at most TILT_MAX.

Usage: python -m models.source_weights run|status <ledger-root> [asset]
`run` goes before cpx-report, `status` after it (it adds the Sources monitor data to summary.json).
"""
from __future__ import annotations

import json
import math
import sys
import time
from datetime import datetime
from pathlib import Path
from typing import Any, Callable

from models.challengers import CLASSES, PROTOCOL, SOURCE, append, iso, read_jsonl
from models.free_sources import WithFree
from models.options import WithOptions
from models.raw_sources import DAY, FREE_SIGNALS, HOUR, SIGNALS, Api, ApiError, Signal

MODEL = "S1-raw-sources"
METHOD = "source-weights-v3"
HORIZON = "24h"
BASE_MODEL = "B1-class-prior"
STEP = 6 * HOUR
TARGET = 24 * HOUR
OVERLAP = TARGET // STEP
HISTORY_DAYS = 180
Z_WINDOW = 30 * DAY
MIN_Z = 40               # samples (10 days) before a source has a signal
MIN_TRAIN = 40           # finished samples before a source makes its first test forecast
MIN_TEST = 60            # test forecasts (15 days) before a source can have a weight
RIDGE = 20.0
LAGS = 2 * OVERLAP       # 2 days; targets overlap for 1 day
FALSE_RATE = 0.05
MAX_WEIGHT = 0.4
WEIGHTS_MAX_AGE = 48 * HOUR
FRESH_ORIGIN = 45 * 60_000
TILT_MAX = 0.05
TILT_SCALE = 0.25
MIN_PROB = 0.01
ETF = "etfflows"         # CryptoPredict X has its own ETF collector: the signal comes from the ledger


class LedgerSignal:
    """3-day ETF net flow from the feature rows that E1 already writes, each usable at its own origin."""

    def __init__(self, root: Path, asset: str):
        self.by = {r["origin_ms"]: r["flow_3d_usd_m"] for r in read_jsonl(root / "features" / "etf" / asset)
                   if r.get("status") == "OK" and isinstance(r.get("flow_3d_usd_m"), (int, float))}

    def at(self, when: int) -> float | None:
        return next((self.by[t] for t in range(when - when % HOUR, when - 4 * HOUR, -HOUR) if t in self.by), None)


class Prices:
    def __init__(self, rows: list[dict[str, Any]]):
        self.p = {r["t"]: float(r["values"]["price"]) for r in rows if (r.get("values") or {}).get("price")}

    def ret(self, start: int, end: int) -> float | None:
        a, b = self.p.get(start), self.p.get(end)
        return math.log(b / a) if a and b else None


def zscore(signal: Any, when: int, cache: dict[int, float | None]) -> float | None:
    def value(t: int) -> float | None:
        if t not in cache:
            cache[t] = signal.at(t)
        return cache[t]
    x = value(when)
    past = [v for t in range(when - STEP, when - Z_WINDOW - 1, -STEP) if (v := value(t)) is not None]
    if x is None or len(past) < MIN_Z:
        return None
    mean = sum(past) / len(past)
    sd = math.sqrt(sum((v - mean) ** 2 for v in past) / len(past))
    return max(-3.0, min(3.0, (x - mean) / sd)) if sd > 1e-12 else None


def targets(prices: Prices, grid: list[int], now: int) -> dict[int, float]:
    """Next-24 h return in units of the usual 24 h move over the 30 days that ended at the origin."""
    out = {}
    for t in grid:
        r = prices.ret(t, t + TARGET) if t + TARGET <= now else None
        past = [v for u in range(t - TARGET, t - Z_WINDOW - 1, -STEP) if (v := prices.ret(u, u + TARGET)) is not None]
        if r is not None and len(past) >= MIN_Z and (scale := math.sqrt(sum(v * v for v in past) / len(past))) > 0:
            out[t] = max(-4.0, min(4.0, r / scale))
    return out


def fit(pairs: list[tuple[float, float]]) -> float:
    return sum(z * y for z, y in pairs) / (sum(z * z for z, _ in pairs) + RIDGE)


def walk(z: dict[int, float], y: dict[int, float]) -> list[tuple[int, float, float]]:
    """(origin, forecast, outcome), learned only from targets that had ended by that origin."""
    times, out = sorted(z), []
    zy = zz = 0.0
    done = 0
    for t in times:
        while times[done] + TARGET <= t:
            u = times[done]
            zy, zz, done = zy + z[u] * y[u], zz + z[u] ** 2, done + 1
        if done >= MIN_TRAIN:
            out.append((t, zy / (zz + RIDGE) * z[t], y[t]))
    return out


def skill_test(rows: list[tuple[int, float, float]]) -> tuple[float, float]:
    """Pearson correlation and its one-sided p-value (null: the forecasts do not help). Rows: (origin, forecast, outcome)."""
    n = len(rows)
    mp, my = sum(p for _, p, _ in rows) / n, sum(v for _, _, v in rows) / n
    sp, sy = math.sqrt(sum((p - mp) ** 2 for _, p, _ in rows) / n), math.sqrt(sum((v - my) ** 2 for _, _, v in rows) / n)
    if sp < 1e-12 or sy < 1e-12:
        return 0.0, 1.0
    a, b = [(p - mp) / sp for _, p, _ in rows], [(v - my) / sy for _, _, v in rows]
    r = sum(x * w for x, w in zip(a, b)) / n
    if r <= 0:
        return r, 1.0
    # Influence values of a correlation, so that the variance is right for r itself and not only for a covariance.
    e = {t: x * w - r * (x * x + w * w) / 2 for (t, _, _), x, w in zip(rows, a, b)}
    var = sum(x * x for x in e.values()) / n
    # Pairs are matched by their real distance in time. A missing origin adds nothing and never moves the others closer.
    var += 2 * sum((1 - k / (LAGS + 1)) * sum(x * e[t - k * STEP] for t, x in e.items() if t - k * STEP in e) / n for k in range(1, LAGS + 1))
    # Never smaller than the known overlap of the targets gives by itself for these forecasts: this estimate is steadier,
    # and a lucky low variance must not create a pass. For samples without overlap it is the variance of independent samples.
    f = {t: x for (t, _, _), x in zip(rows, a)}
    near = [sum(x * f[t - k * STEP] for t, x in f.items() if t - k * STEP in f) / n for k in range(1, OVERLAP)]
    floor = (1 - r * r) * (1 + 2 * sum((1 - k / OVERLAP) * max(0.0, c) for k, c in enumerate(near, 1)))
    t = r / math.sqrt(max(var, floor) / n)
    df = n / OVERLAP - 2
    normal = t * (1 - 1 / (4 * df)) / math.sqrt(1 + t * t / (2 * df))     # Student t to normal
    return r, math.erfc(normal / math.sqrt(2)) / 2


def survivors(p: dict[str, float]) -> set[str]:
    """Benjamini-Hochberg: the sources that pass after counting how many were tested."""
    order = sorted(p, key=lambda k: p[k])
    last = max((i for i, k in enumerate(order, 1) if p[k] <= FALSE_RATE * i / len(order)), default=0)
    return set(order[:last])


def assess_source(signal: Any, y: dict[int, float], grid: list[int]) -> dict[str, Any]:
    cache: dict[int, float | None] = {}
    z = {t: v for t in grid if t in y and (v := zscore(signal, t, cache)) is not None}
    tested = walk(z, y)
    row = {"n_test": len(tested), "skill": None, "p_value": None, "link": None}
    if len(tested) < MIN_TEST:
        return {**row, "reason": "not enough history yet"}
    skill, p = skill_test(tested)
    return {**row, "skill": round(skill, 4), "p_value": round(p, 6), "link": round(fit([(z[t], y[t]) for t in z]), 6), "reason": "no proven help"}


def scale(raw: dict[str, float]) -> dict[str, float]:
    """Sum of 1, no source above MAX_WEIGHT. If too few sources pass, the sum stays below 1."""
    weights = {k: 0.0 for k in raw}
    free, left = {k: v for k, v in raw.items() if v > 0}, 1.0
    while free and left > 1e-12:
        total = sum(free.values())
        over = [k for k, v in free.items() if v / total * left > MAX_WEIGHT]
        if not over:
            weights.update({k: v / total * left for k, v in free.items()})
            break
        for k in over:
            weights[k] = MAX_WEIGHT
            left -= MAX_WEIGHT
            del free[k]
    return {k: round(v, 4) for k, v in weights.items()}


def assess(root: Path, asset: str, api: Api, now: int) -> dict[str, Any]:
    end = now - now % HOUR
    start = end - HISTORY_DAYS * DAY
    prices = Prices(api.history("btc", start, end))
    grid = [t for t in range(start - start % STEP + STEP, end + 1, STEP)]
    y = targets(prices, grid, now)
    if len(y) < MIN_TRAIN + MIN_TEST:
        raise ApiError("Bitcoin price history is too short for the assessment")
    found: dict[str, dict[str, Any]] = {}
    for source in [*SIGNALS, *FREE_SIGNALS, ETF]:
        try:
            signal = LedgerSignal(root, asset) if source == ETF else Signal(source, api.history(source, start, end))
            found[source] = assess_source(signal, y, grid)
        except ApiError as e:
            found[source] = {"n_test": 0, "skill": None, "p_value": None, "link": None, "reason": str(e)}
    passed = survivors({k: v["p_value"] for k, v in found.items() if v["p_value"] is not None})
    for k in passed:
        found[k]["reason"] = ""
    weights = scale({k: v["skill"] if k in passed else 0.0 for k, v in found.items()})
    return {"day": iso(now)[:10], "computed_at": iso(now), "asset": asset, "method": METHOD, "horizon": HORIZON,
            "n_tested": sum(v["p_value"] is not None for v in found.values()), "false_rate": FALSE_RATE,
            "sources": [{"id": k, "weight": weights[k], **{f: v[f] for f in ("skill", "p_value", "n_test", "link", "reason")}}
                        for k, v in found.items()]}


def ms(text: str) -> int:
    return int(datetime.fromisoformat(text.replace("Z", "+00:00")).timestamp() * 1000)


def plan(root: Path, asset: str) -> dict[str, Any] | None:
    rows = read_jsonl(root / "forecasts" / asset)
    if not rows:
        return None
    origin = max(f["origin_ms"] for f in rows)
    at = [f for f in rows if f["origin_ms"] == origin and f["horizon"] == HORIZON]
    if any(f["model"] == MODEL for f in at):
        return None
    return next((f for f in at if f["model"] == BASE_MODEL), None)


def tilt(base: list[float], push: float) -> list[float]:
    up, down, neutral = base
    t = TILT_MAX * math.tanh(push / TILT_SCALE)
    moved = min(abs(t), max((down if t > 0 else up) - MIN_PROB, 0.0)) * (1 if t > 0 else -1)
    return [round(up + moved, 6), round(down - moved, 6), round(neutral, 6)]


def no_prediction(root: Path, asset: str, origin: int, now: int, reason: str) -> None:
    if any(e.get("type") == "no_prediction" and MODEL in e.get("models", []) and e.get("asset") == asset
           and e.get("origin") == iso(origin) for e in read_jsonl(root / "events")):
        return
    append(root / "events" / f"{iso(now)[:7]}.jsonl", [{
        "at": iso(now), "type": "no_prediction", "asset": asset, "origin": iso(origin), "models": [MODEL], "reason": reason}])


def forecast(root: Path, asset: str, api: Api, weights: dict[str, Any] | None, now: int) -> str:
    base = plan(root, asset)
    if base is None:
        return "nothing to do"
    origin = base["origin_ms"]
    if now - origin > FRESH_ORIGIN:
        return "origin is older than 45 min; skipped"
    if weights is None or now - ms(weights["computed_at"]) > WEIGHTS_MAX_AGE:
        no_prediction(root, asset, origin, now, "no source assessment from the last 48 hours")
        return "NO_PREDICTION (no recent assessment)"
    chosen = [s for s in weights["sources"] if s["weight"] > 0]
    if not chosen:
        no_prediction(root, asset, origin, now, "no source has proven help in today's assessment")
        return "NO_PREDICTION (no source with a weight)"
    push, used, skipped = 0.0, [], []
    try:
        ok = {s["id"] for s in api.latest() if s["status"] == "ok"} | {ETF}
    except ApiError:
        ok = {ETF}
    for s in chosen:
        if s["id"] not in ok:
            skipped.append(s["id"])
            continue
        try:
            signal = (LedgerSignal(root, asset) if s["id"] == ETF else
                      Signal(s["id"], api.history(s["id"], origin - Z_WINDOW - 14 * DAY, origin)))
            z = zscore(signal, origin, {})
        except ApiError:
            z = None
        if z is None:
            skipped.append(s["id"])
            continue
        push += s["weight"] * s["link"] * z
        used.append(s["id"])
    if not used:
        no_prediction(root, asset, origin, now, "every source with a weight is stale")
        return "NO_PREDICTION (all stale)"
    month = iso(origin)[:7]
    append(root / "forecasts" / asset / f"{month}.jsonl", [{
        "origin_ms": origin, "origin_utc": iso(origin), "data_cutoff_utc": iso(origin), "created_at": iso(now), "asset": asset,
        "source": SOURCE, "horizon": HORIZON, "n_bars": base["n_bars"], "target_utc": base["target_utc"], "model": MODEL,
        "classes": CLASSES, "probs": tilt(base["probs"], push), "k": base["k"], "sigma": base["sigma"], "band": base["band"],
        "n_train": base["n_train"], "protocol": PROTOCOL, "base_model": BASE_MODEL,
        "model_params": {"tilt_max": TILT_MAX, "tilt_scale": TILT_SCALE, "method": METHOD},
        "source_weights_computed_at": weights["computed_at"], "sources_used": used, "sources_stale": skipped}])
    return f"forecast written; {len(used)} sources used, {len(skipped)} stale"


def record_status(root: Path, api: Api, weights: dict[str, Any] | None, now: int) -> None:
    """The Sources monitor reads this from summary.json: status, times and today's weight. Never a value."""
    path = root / "summary.json"
    summary = json.loads(path.read_text(encoding="utf-8"))
    by = {s["id"]: s for s in (weights or {}).get("sources", [])}
    def utc(t: Any) -> str | None:
        return iso(int(t)) if isinstance(t, (int, float)) else None
    try:
        rows = [{"id": s["id"], "provider": s["provider"], "group": s["group"], "status": "ok" if s["status"] == "ok" else "stale",
                 "reason": s["reason"], "last_data_utc": utc(s["observed_at"]), "weight": by.get(s["id"], {}).get("weight")} for s in api.latest()]
        summary["sources"] = {"checked_at": iso(now), "weights_at": (weights or {}).get("computed_at"),
                              "etf_weight": by.get(ETF, {}).get("weight"), "rows": rows}
    except ApiError as e:
        summary["sources"] = {"checked_at": iso(now), "error": str(e), "rows": []}
    path.write_text(json.dumps(summary, indent=2, allow_nan=False) + "\n", encoding="utf-8")


def main(argv: list[str], api: Api | None = None, clock: Callable[[], int] = lambda: int(time.time() * 1000)) -> int:
    command, root, asset = argv[1], Path(argv[2]), argv[3] if len(argv) > 3 else "BTC"
    api = api or WithFree(WithOptions(Api.from_env(), root, clock), clock)
    folder = root / "features" / "source-weights" / asset
    stored = read_jsonl(folder)
    if command == "status":
        record_status(root, api, stored[-1] if stored else None, clock())
        return 0
    now = clock()
    weights = next((w for w in stored if w["day"] == iso(now)[:10]), None)
    if weights is None:
        try:
            weights = assess(root, asset, api, now)
            weights["computed_at"] = iso(clock())
            append(folder / f"{weights['day'][:7]}.jsonl", [weights])
            used = sum(s["weight"] > 0 for s in weights["sources"])
            print(f"{asset}: daily source assessment {weights['day']}: {used} of {len(weights['sources'])} sources have a weight")
        except ApiError as e:
            # The last assessment stays in use, up to WEIGHTS_MAX_AGE. The next hourly run tries again.
            print(f"::warning::{asset}: daily source assessment failed: {e}")
            weights = stored[-1] if stored else None
    print(f"{asset}: {MODEL} {forecast(root, asset, api, weights, clock())}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
