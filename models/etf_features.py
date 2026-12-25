"""Point-in-time ETF flow features from the private CryptoETF.today store.

Owner decision (19 Dec 2026): ETF flows are used directly as prediction
inputs. Raw rows stay private. Owner decision 132 (25 Dec 2026): the exact
values of ``features`` stay private too. The public ledger gets only
``public_features``: the 3-day flow in steps of 250 million dollars, plus the
snapshot reference and SHA-256.

Rules:
- Only snapshots with ``first_seen_utc <= origin`` are visible at an origin.
- Within the visible snapshot, only days strictly before the origin's UTC
  date are used (a day's flow is published T+1).
- A zero on a weekend, or on a day not yet published, is missing, not zero
  flow. The provider writes 0 in both cases.
"""
from __future__ import annotations

import hashlib
import json
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any, Iterable

FEATURE_SET = "etf-flow-v1"
WINDOWS = (1, 3, 5)
PUBLIC_SET = "etf-flow-v2"
PUBLIC_STEP_USD_M = 250


class SnapshotInvalid(ValueError):
    """A private snapshot field cannot be trusted: no feature is derived.

    Messages are fixed text and never quote the private value: they go to the
    public ledger."""


def _ts(text: Any) -> datetime:
    """Timezone-aware UTC timestamp; anything else is invalid, never guessed."""
    if not isinstance(text, str):
        raise SnapshotInvalid("timestamp is not text")
    try:
        t = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError as e:
        raise SnapshotInvalid("malformed timestamp") from e
    if t.tzinfo is None:
        raise SnapshotInvalid("timestamp without timezone")
    return t


def read_snapshots(raw_dir: Path) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for path in sorted(raw_dir.glob("*.jsonl")):
        with path.open(encoding="utf-8") as f:
            rows.extend(json.loads(line) for line in f if line.strip())
    return rows


def visible_snapshot(snapshots: Iterable[dict[str, Any]], asset_path: str,
                     origin: datetime) -> dict[str, Any] | None:
    """Latest snapshot for the asset first seen at or before the origin."""
    best = None
    for s in snapshots:
        if s.get("asset_path") != asset_path:
            continue
        seen = _ts(s.get("first_seen_utc"))
        if seen <= origin and (best is None or seen >= _ts(best["first_seen_utc"])):
            best = s
    return best


def daily_flows(snapshot: dict[str, Any], origin: datetime) -> list[tuple[date, float]]:
    """Usable (date, net flow in USD m) pairs, oldest first."""
    cutoff = origin.date()
    out = []
    for row in snapshot["raw_response"]["days"]:
        try:
            d = date.fromisoformat(row["date"])
        except (KeyError, TypeError, ValueError) as e:
            raise SnapshotInvalid("malformed daily date") from e
        v = row.get("netFlowUsdM")
        if v is not None and (isinstance(v, bool) or not isinstance(v, (int, float))
                              or v != v or v in (float("inf"), float("-inf"))):
            raise SnapshotInvalid("malformed daily flow")
        if d >= cutoff or v is None:
            continue
        if v == 0 and d.weekday() >= 5:
            continue
        out.append((d, float(v)))
    out.sort()
    # A trailing zero may be a day not yet published: drop it.
    while out and out[-1][1] == 0:
        out.pop()
    return out


def is_sha256_hex(v: Any) -> bool:
    return isinstance(v, str) and len(v) == 64 and all(c in "0123456789abcdef" for c in v)


def days_digest(snapshot: dict[str, Any]) -> str:
    """SHA-256 of the daily rows, canonicalised exactly as the private collector does."""
    canon = json.dumps(snapshot["raw_response"]["days"], sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(canon.encode("utf-8")).hexdigest()


def features(snapshots: list[dict[str, Any]], asset_path: str,
             origin_ms: int) -> dict[str, Any]:
    """ETF features for one asset at one origin. Values are None when missing."""
    origin = datetime.fromtimestamp(origin_ms / 1000, tz=timezone.utc)
    base: dict[str, Any] = {"feature_set": FEATURE_SET, "asset_path": asset_path,
                            "origin_ms": origin_ms}
    try:
        return _features(snapshots, asset_path, origin, base)
    except SnapshotInvalid as e:
        return {**base, "status": "SNAPSHOT_INVALID", "invalid_reason": str(e),
                **{f"flow_{n}d_usd_m": None for n in WINDOWS},
                "last_flow_date": None, "last_flow_age_days": None,
                "snapshot_first_seen_utc": None, "snapshot_sha256": None}


def public_features(feat: dict[str, Any]) -> dict[str, Any]:
    """What the public ledger may carry. An exact 1, 3 or 5-day sum, repeated every day, gives the daily values away."""
    row = {k: v for k, v in feat.items() if k not in {f"flow_{n}d_usd_m" for n in WINDOWS}}
    flow = feat["flow_3d_usd_m"]
    return {**row, "feature_set": PUBLIC_SET, "flow_step_usd_m": PUBLIC_STEP_USD_M,
            "flow_3d_usd_m": None if flow is None else PUBLIC_STEP_USD_M * round(flow / PUBLIC_STEP_USD_M)}


def _features(snapshots: list[dict[str, Any]], asset_path: str, origin: datetime,
              base: dict[str, Any]) -> dict[str, Any]:
    snap = visible_snapshot(snapshots, asset_path, origin)
    if snap is None:
        return {**base, "status": "NO_DATA", **{f"flow_{n}d_usd_m": None for n in WINDOWS},
                "last_flow_date": None, "last_flow_age_days": None,
                "snapshot_first_seen_utc": None,
                "snapshot_sha256": None}
    computed = days_digest(snap)
    stored = snap.get("days_sha256")
    # The stored checksum is required and must match exactly: a missing or
    # malformed one is never replaced by the recomputed value.
    if stored is None:
        bad = "CHECKSUM_MISSING"
    elif not is_sha256_hex(stored):
        bad = "CHECKSUM_INVALID"
    elif stored != computed:
        bad = "CHECKSUM_MISMATCH"
    else:
        bad = None
    if bad:
        return {**base, "status": bad, **{f"flow_{n}d_usd_m": None for n in WINDOWS},
                "last_flow_date": None, "last_flow_age_days": None,
                "snapshot_first_seen_utc": snap["first_seen_utc"], "snapshot_sha256": computed}
    flows = daily_flows(snap, origin)
    vals = {f"flow_{n}d_usd_m": (round(sum(v for _, v in flows[-n:]), 1)
                                 if len(flows) >= n else None) for n in WINDOWS}
    return {
        **base,
        "status": "OK" if flows else "NO_DATA",
        **vals,
        "last_flow_date": flows[-1][0].isoformat() if flows else None,
        "last_flow_age_days": (origin.date() - flows[-1][0]).days if flows else None,
        "snapshot_first_seen_utc": snap["first_seen_utc"],
        # Recomputed here from the rows used, never copied from the store.
        "snapshot_sha256": computed,
    }
