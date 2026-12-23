"""G1: CoinGecko global-market challenger, 24h horizon (QUI-66).

Usage: python -m models.coingecko_model <ledger-root> [asset]

Same pattern as E1: start from the B1 class-prior probabilities and tilt them
by one fixed, documented rule, not fitted:
tilt = TILT_MAX * tanh(mcap_change_24h_pct / CHANGE_SCALE_PCT).
Only feature rows collected (and last updated by the provider) at or before
the forecast origin are visible. Missing or stale data gives a
`no_prediction` event, never a guess. Scored like every other model and not
promoted without evidence.
"""
from __future__ import annotations

import math
import sys
import time
from pathlib import Path
from typing import Any

from models.challengers import CLASSES, PROTOCOL, SOURCE, append, iso, read_jsonl

MODEL = "G1-coingecko-global"
HORIZON = "24h"
BASE_MODEL = "B1-class-prior"
FEATURE_SOURCE = "coingecko-global-v1"
TILT_MAX = 0.10
CHANGE_SCALE_PCT = 3.0
MAX_AGE_MS = 3 * 3_600_000
MIN_PROB = 0.01


def tilt(base: list[float], change_pct: float) -> list[float]:
    """Move probability between UP and DOWN; NEUTRAL is unchanged."""
    up, down, neutral = base
    t = TILT_MAX * math.tanh(change_pct / CHANGE_SCALE_PCT)
    if t > 0:
        moved = min(t, max(down - MIN_PROB, 0.0))
        up, down = up + moved, down - moved
    elif t < 0:
        moved = min(-t, max(up - MIN_PROB, 0.0))
        up, down = up - moved, down + moved
    return [round(up, 6), round(down, 6), round(neutral, 6)]


def visible(rows: list[dict[str, Any]], origin: int) -> dict[str, Any] | None:
    """Latest usable row known at the origin, or None if missing or stale."""
    known = [r for r in rows
             if r.get("source") == FEATURE_SOURCE
             and r.get("collected_at_ms", origin + 1) <= origin
             and r.get("provider_updated_at_ms", origin + 1) <= origin]
    if not known:
        return None
    best = max(known, key=lambda r: r["collected_at_ms"])
    oldest = min(best["collected_at_ms"], best["provider_updated_at_ms"])
    return best if origin - oldest <= MAX_AGE_MS else None


def run(root: Path, asset: str, now: int) -> str:
    forecasts = read_jsonl(root / "forecasts" / asset)
    if not forecasts:
        return "nothing to do"
    origin = max(f["origin_ms"] for f in forecasts)
    at = [f for f in forecasts if f["origin_ms"] == origin and f["horizon"] == HORIZON]
    base = next((f for f in at if f["model"] == BASE_MODEL), None)
    if base is None or any(f["model"] == MODEL for f in at):
        return "nothing to do"
    if now - origin > 45 * 60_000:
        return f"origin {iso(origin)} is older than 45 min; skipped"
    feat = visible(read_jsonl(root / "features" / "coingecko"), origin)
    if feat is None:
        seen = any(e.get("type") == "no_prediction" and MODEL in e.get("models", [])
                   and e.get("origin") == iso(origin)
                   for e in read_jsonl(root / "events"))
        if not seen:
            append(root / "events" / f"{iso(now)[:7]}.jsonl", [{
                "at": iso(now), "type": "no_prediction", "asset": asset,
                "origin": iso(origin), "models": [MODEL],
                "reason": "no fresh CoinGecko feature known at the origin"}])
        return f"NO_PREDICTION at {iso(origin)}"
    month = iso(feat["collected_at_ms"])[:7]
    append(root / "forecasts" / asset / f"{iso(origin)[:7]}.jsonl", [{
        "origin_ms": origin, "origin_utc": iso(origin), "data_cutoff_utc": iso(origin),
        "created_at": iso(now), "asset": asset, "source": SOURCE,
        "horizon": HORIZON, "n_bars": base["n_bars"], "target_utc": base["target_utc"],
        "model": MODEL, "classes": CLASSES,
        "probs": tilt(base["probs"], feat["mcap_change_24h_pct"]),
        "k": base["k"], "sigma": base["sigma"], "band": base["band"],
        "n_train": base["n_train"], "protocol": PROTOCOL, "base_model": BASE_MODEL,
        "model_params": {"tilt_max": TILT_MAX, "change_scale_pct": CHANGE_SCALE_PCT,
                         "feature": "mcap_change_24h_pct"},
        "cg_feature_ref": f"features/coingecko/{month}.jsonl#collected_at_ms={feat['collected_at_ms']}",
        "cg_observations_sha256": feat["observations_sha256"],
    }])
    return f"origin={iso(origin)} forecast written"


def main(argv: list[str]) -> int:
    asset = argv[2] if len(argv) > 2 else "BTC"
    print(f"{asset}: G1 {run(Path(argv[1]), asset, int(time.time() * 1000))}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
