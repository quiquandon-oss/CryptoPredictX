"""E1: ETF-flow model, 24h horizon (owner decision 19 Dec 2026: ETF flows are
used directly for prediction).

Usage: python -m models.etf_model <ledger-root> <research-root> [asset]

For the latest origin that has a B1 class-prior 24h forecast and no E1
forecast yet, this script:

1. builds point-in-time ETF features (`models.etf_features`) from the private
   store, using only snapshots first seen at or before the origin;
2. starts from the B1 class-prior probabilities and tilts them by the 3-day
   net flow, in steps of 250 million dollars (owner decision 132: the public
   probabilities must not give the exact flow away): tilt = TILT_MAX * tanh(flow_3d / FLOW_SCALE_USD_M). A positive
   tilt moves probability from DOWN to UP, a negative one from UP to DOWN;
3. appends the forecast (same band, target and protocol as the baselines),
   and the derived feature record to `features/etf/<asset>/<YYYY-MM>.jsonl`.

Raw ETF rows are never written or printed. The tilt is a fixed, documented
rule, not fitted: there is not yet enough history to fit anything. It is
scored like every other model and is not promoted without evidence.
Missing or stale ETF data gives a `no_prediction` event, never a guess.
"""
from __future__ import annotations

import math
import sys
import time
from pathlib import Path
from typing import Any

from models.challengers import CLASSES, PROTOCOL, SOURCE, append, iso, read_jsonl
from models.etf_features import features, public_features, read_snapshots

MODEL = "E1-etf-flow"
HORIZON = "24h"
BASE_MODEL = "B1-class-prior"
TILT_MAX = 0.10
FLOW_SCALE_USD_M = 1000.0
MAX_AGE_DAYS = 4
MIN_PROB = 0.01
ASSET_PATH = {"BTC": "btc", "ETH": "eth", "SOL": "sol", "LINK": "link", "HYPE": "hyp"}


def tilt(base: list[float], flow_3d: float) -> list[float]:
    """Move probability between UP and DOWN; NEUTRAL is unchanged."""
    up, down, neutral = base
    t = TILT_MAX * math.tanh(flow_3d / FLOW_SCALE_USD_M)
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


def forecast_row(base: dict[str, Any], feat: dict[str, Any], asset: str,
                 now_iso: str, feature_ref: str) -> dict[str, Any]:
    o = base["origin_ms"]
    return {
        "origin_ms": o, "origin_utc": iso(o), "data_cutoff_utc": iso(o),
        "created_at": now_iso, "asset": asset, "source": SOURCE,
        "horizon": HORIZON, "n_bars": base["n_bars"], "target_utc": base["target_utc"],
        "model": MODEL, "classes": CLASSES, "probs": tilt(base["probs"], feat["flow_3d_usd_m"]),
        "k": base["k"], "sigma": base["sigma"], "band": base["band"], "n_train": base["n_train"],
        "protocol": PROTOCOL, "base_model": BASE_MODEL,
        "model_params": {"tilt_max": TILT_MAX, "flow_scale_usd_m": FLOW_SCALE_USD_M,
                         "feature": "flow_3d_usd_m",
                         "flow_step_usd_m": feat.get("flow_step_usd_m")},
        "etf_feature_set": feat["feature_set"], "etf_feature_ref": feature_ref,
        "etf_snapshot_sha256": feat["snapshot_sha256"],
    }


CHECKSUM_REASONS = {
    "CHECKSUM_MISMATCH": "ETF snapshot checksum mismatch",
    "CHECKSUM_MISSING": "ETF snapshot checksum missing",
    "CHECKSUM_INVALID": "ETF snapshot checksum malformed",
}


def unavailable_reason(feat: dict[str, Any]) -> str | None:
    if feat["status"] in CHECKSUM_REASONS:
        return CHECKSUM_REASONS[feat["status"]]
    if feat["status"] == "SNAPSHOT_INVALID":
        return "ETF snapshot invalid: " + feat.get("invalid_reason", "unknown")
    if feat["status"] != "OK" or feat["flow_3d_usd_m"] is None:
        return "ETF features unavailable"
    if feat["last_flow_age_days"] > MAX_AGE_DAYS:
        return f"ETF flow stale ({feat['last_flow_age_days']} days)"
    return None


def has_no_prediction(root: Path, origin: int) -> bool:
    return any(e.get("type") == "no_prediction" and MODEL in e.get("models", [])
               and e.get("origin") == iso(origin) for e in read_jsonl(root / "events"))


def record_no_prediction(root: Path, asset: str, origin: int, now: int, reason: str) -> None:
    """Idempotent: at most one E1 no_prediction event per origin."""
    if has_no_prediction(root, origin):
        return
    append(root / "events" / f"{iso(now)[:7]}.jsonl", [{
        "at": iso(now), "type": "no_prediction", "asset": asset, "origin": iso(origin),
        "models": [MODEL], "reason": reason}])


def record_step_failure(root: Path, asset: str, reason: str) -> int:
    """Called by the workflow when the private checkout or E1 itself failed."""
    now = int(time.time() * 1000)
    base = plan(root, asset)
    if base is None:
        print(f"{asset}: E1 failure not recorded (E1 already present or no origin)")
        return 0
    origin = base["origin_ms"]
    if has_no_prediction(root, origin):
        return 0
    record_no_prediction(root, asset, origin, now, reason)
    print(f"{asset}: E1 NO_PREDICTION ({reason})")
    return 0


def main(argv: list[str]) -> int:
    if len(argv) > 1 and argv[1] == "--step-failed":
        # python -m models.etf_model --step-failed <ledger-root> <asset> <reason>
        return record_step_failure(Path(argv[2]), argv[3], argv[4])
    root, research = Path(argv[1]), Path(argv[2])
    asset = argv[3] if len(argv) > 3 else "BTC"
    now = int(time.time() * 1000)
    base = plan(root, asset)
    if base is None:
        print(f"{asset}: E1 nothing to do")
        return 0
    origin = base["origin_ms"]
    if now - origin > 45 * 60_000:
        print(f"{asset}: E1 origin {iso(origin)} is older than 45 min; skipped")
        return 0
    feat_dir = root / "features" / "etf" / asset
    month = iso(origin)[:7]
    stored = [r for r in read_jsonl(feat_dir) if r.get("origin_ms") == origin]
    if stored:
        # A previous run stopped after the feature row: finish from that row,
        # never recompute it (the private store may have changed since).
        feat, new_row = public_features(stored[-1]), False
    else:
        snaps = read_snapshots(research / "etf" / "raw")
        feat, new_row = public_features(features(snaps, ASSET_PATH[asset], origin)), True
    reason = unavailable_reason(feat)
    if new_row:
        feat_row = {**feat, "asset": asset, "origin_utc": iso(origin), "created_at": iso(now)}
        append(feat_dir / f"{month}.jsonl", [feat_row])
    if reason:
        # Also on a retry that reuses the stored row: the event may be the
        # part that was lost.
        record_no_prediction(root, asset, origin, now, reason)
        print(f"{asset}: E1 NO_PREDICTION ({reason})")
        return 0
    ref = f"features/etf/{asset}/{month}.jsonl#origin_ms={origin}"
    row = forecast_row(base, feat, asset, iso(now), ref)
    append(root / "forecasts" / asset / f"{month}.jsonl", [row])
    print(f"{asset}: E1 origin={iso(origin)} forecast written; last_flow_age_days={feat['last_flow_age_days']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
