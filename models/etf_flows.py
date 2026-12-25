"""Public ETF-flow feature rows for assets without a base forecast (QUI-79 stage 1).

Usage: python -m models.etf_flows <ledger-root> <research-root> HYPE LINK

Writes one derived row per asset and origin to
``features/etf/<asset>/<YYYY-MM>.jsonl``, with the same fields and the same
fail-closed checks as E1 (``models.etf_features``). No forecast is made: HYPE
and LINK have no base forecast pipeline (stage 2). Raw rows are never written
or printed. The origin is the latest BTC forecast origin of the same run.

LINK publishes trading days only. Its windows therefore count the last 1, 3 or
5 trading days, and ``last_flow_age_days`` counts calendar days (3 on a Monday
after a Friday row; more after a market holiday). A trailing zero is dropped as
"not yet published", so a real zero-flow last day is also dropped.
"""
from __future__ import annotations

import sys
import time
from pathlib import Path

from models.challengers import append, iso, read_jsonl
from models.etf_features import features, public_features, read_snapshots
from models.etf_model import ASSET_PATH

ORIGIN_ASSET = "BTC"
MAX_ORIGIN_AGE_MS = 45 * 60_000


def latest_origin(root: Path) -> int | None:
    rows = read_jsonl(root / "forecasts" / ORIGIN_ASSET)
    return max((r["origin_ms"] for r in rows), default=None)


def write_row(root: Path, research: Path, asset: str, origin: int, now: int) -> str:
    """Append the feature row once; return its status (or 'PRESENT')."""
    feat_dir = root / "features" / "etf" / asset
    if any(r.get("origin_ms") == origin for r in read_jsonl(feat_dir)):
        return "PRESENT"
    feat = public_features(features(read_snapshots(research / "etf" / "raw"), ASSET_PATH[asset], origin))
    row = {**feat, "asset": asset, "origin_utc": iso(origin), "created_at": iso(now)}
    append(feat_dir / f"{iso(origin)[:7]}.jsonl", [row])
    return feat["status"]


def main(argv: list[str]) -> int:
    root, research, assets = Path(argv[1]), Path(argv[2]), argv[3:]
    now = int(time.time() * 1000)
    origin = latest_origin(root)
    if origin is None or now - origin > MAX_ORIGIN_AGE_MS:
        print("ETF features: no current origin; nothing written")
        return 0
    failed = 0
    for asset in assets:
        # One asset's failure must not stop the other. Exception text is not
        # printed: it can quote private values.
        try:
            print(f"{asset}: ETF features {write_row(root, research, asset, origin, now)}")
        except Exception as e:  # noqa: BLE001
            failed = 1
            print(f"{asset}: ETF features failed ({type(e).__name__})")
    return failed


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
