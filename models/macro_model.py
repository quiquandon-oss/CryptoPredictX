"""M1: macro-rates model, 24h horizon (QUI-60 stage 2, candidate only, DISABLED by default).

Same pattern as E1 (``models.etf_model``): start from the B1 class-prior probabilities and
tilt UP/DOWN by a fixed, documented rule. NEUTRAL is unchanged. Nothing is fitted: there is
no history to fit on. The rule is a hypothesis, not a finding: a 5-observation rise in the
Treasury 10Y yield tightens financial conditions, so probability moves from UP to DOWN, and a
fall moves it from DOWN to UP:

    tilt = -TILT_MAX * tanh(d10y_5d_pp / SCALE_PP)

Spread and ECB changes are recorded as evidence only; they do not enter the tilt. The model is
scored like every other model and is not promoted without evidence and an owner decision.
Missing, stale or invalid data gives a ``no_prediction`` event, never a guess. The event is an
immutable ATTEMPT-HISTORY record (``semantics: attempt_history``): if a later run inside the same
45-minute window succeeds, the forecast is the outcome for the origin and the earlier event stays.

Usage: python -m models.macro_model <ledger-root> <research-root> [asset]
It refuses to run unless ``CPX_M1_ENABLED=1``: activation needs the ECB/Treasury terms, vintage
and storage decisions from the owner (QUI-60). No workflow sets it.
"""
from __future__ import annotations

import math
import os
import sys
import time
from pathlib import Path
from typing import Any

from models.challengers import CLASSES, PROTOCOL, SOURCE, append, iso, read_jsonl
from models.macro_features import FEATURE_SET, features, read_snapshots

MODEL = "M1-macro-rates"
HORIZON = "24h"
BASE_MODEL = "B1-class-prior"
TILT_MAX = 0.05
SCALE_PP = 0.25
MAX_AGE_DAYS = 4
MIN_PROB = 0.01


def tilt(base: list[float], d10y_5d_pp: float) -> list[float]:
    up, down, neutral = base
    t = -TILT_MAX * math.tanh(d10y_5d_pp / SCALE_PP)
    if t > 0:
        moved = min(t, max(down - MIN_PROB, 0.0))
        up, down = up + moved, down - moved
    elif t < 0:
        moved = min(-t, max(up - MIN_PROB, 0.0))
        up, down = up - moved, down + moved
    return [round(up, 6), round(down, 6), round(neutral, 6)]


def plan(root: Path, asset: str) -> dict[str, Any] | None:
    fc = read_jsonl(root / "forecasts" / asset)
    if not fc:
        return None
    origin = max(f["origin_ms"] for f in fc)
    at = [f for f in fc if f["origin_ms"] == origin and f["horizon"] == HORIZON]
    if any(f["model"] == MODEL for f in at):
        return None
    return next((f for f in at if f["model"] == BASE_MODEL), None)


def unavailable_reason(feat: dict[str, Any]) -> str | None:
    if feat["status"] == "SNAPSHOT_INVALID":
        return "macro snapshot invalid: " + feat.get("invalid_reason", "unknown")
    if feat["status"] == "INSUFFICIENT_HISTORY":
        return f"macro history insufficient ({feat['n_obs']} observations)"
    if feat["status"] != "OK" or feat["d10y_5d_pp"] is None:
        return "macro features unavailable"
    if feat["age_days"] > MAX_AGE_DAYS:
        return f"macro data stale ({feat['age_days']} days)"
    return None


def forecast_row(base: dict[str, Any], feat: dict[str, Any], asset: str,
                 now_iso: str, feature_ref: str) -> dict[str, Any]:
    o = base["origin_ms"]
    return {
        "origin_ms": o, "origin_utc": iso(o), "data_cutoff_utc": iso(o),
        "created_at": now_iso, "asset": asset, "source": SOURCE,
        "horizon": HORIZON, "n_bars": base["n_bars"], "target_utc": base["target_utc"],
        "model": MODEL, "classes": CLASSES,
        "probs": tilt(base["probs"], feat["d10y_5d_pp"]),
        "k": base["k"], "sigma": base["sigma"], "band": base["band"], "n_train": base["n_train"],
        "protocol": PROTOCOL, "base_model": BASE_MODEL,
        "model_params": {"tilt_max": TILT_MAX, "scale_pp": SCALE_PP, "feature": "d10y_5d_pp"},
        "macro_feature_set": FEATURE_SET, "macro_feature_ref": feature_ref,
        "macro_ust_10y_sha256": feat["ust_10y_sha256"],
    }


def has_no_prediction(root: Path, asset: str, origin: int) -> bool:
    """One event per model, asset and origin: another asset's event must not suppress this one."""
    return any(e.get("type") == "no_prediction" and MODEL in e.get("models", [])
               and e.get("asset") == asset and e.get("origin") == iso(origin)
               for e in read_jsonl(root / "events"))


def record_no_prediction(root: Path, asset: str, origin: int, now: int, reason: str) -> None:
    if has_no_prediction(root, asset, origin):
        return
    append(root / "events" / f"{iso(now)[:7]}.jsonl", [{
        "at": iso(now), "type": "no_prediction", "asset": asset, "origin": iso(origin),
        "models": [MODEL], "reason": reason, "semantics": "attempt_history"}])


def main(argv: list[str]) -> int:
    if os.environ.get("CPX_M1_ENABLED") != "1":
        print("M1 disabled (candidate only; owner/legal activation pending); nothing written")
        return 0
    root, research = Path(argv[1]), Path(argv[2])
    asset = argv[3] if len(argv) > 3 else "BTC"
    now = int(time.time() * 1000)
    base = plan(root, asset)
    if base is None:
        print(f"{asset}: M1 nothing to do")
        return 0
    origin = base["origin_ms"]
    if now - origin > 45 * 60_000:
        print(f"{asset}: M1 origin {iso(origin)} is older than 45 min; skipped")
        return 0
    feat_dir = root / "features" / "macro" / asset
    month = iso(origin)[:7]
    stored = [r for r in read_jsonl(feat_dir) if r.get("origin_ms") == origin]
    if stored:
        # A previous run stopped after writing an OK feature row: finish from that row and never
        # recompute it (the private store may have changed since).
        feat, new_row = stored[-1], False
    else:
        feat, new_row = features(read_snapshots(research / "macro" / "raw"), origin), True
    reason = unavailable_reason(feat)
    if reason:
        # A failed evaluation is NOT stored as a feature row: a snapshot that arrives late (or
        # a corrected one) must be able to recover this origin on the next run inside the
        # 45-minute window. Only one no_prediction event per asset and origin is written.
        record_no_prediction(root, asset, origin, now, reason)
        print(f"{asset}: M1 NO_PREDICTION ({reason})")
        return 0
    if new_row:
        append(feat_dir / f"{month}.jsonl",
               [{**feat, "asset": asset, "origin_utc": iso(origin), "created_at": iso(now)}])
    ref = f"features/macro/{asset}/{month}.jsonl#origin_ms={origin}"
    append(root / "forecasts" / asset / f"{month}.jsonl",
           [forecast_row(base, feat, asset, iso(now), ref)])
    print(f"{asset}: M1 origin={iso(origin)} forecast written; age_days={feat['age_days']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
