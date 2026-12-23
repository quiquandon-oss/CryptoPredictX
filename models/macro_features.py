"""Point-in-time macro rate features from ECB and U.S. Treasury snapshots (QUI-60 stage 2).

Candidate only: nothing here is wired into a workflow, and the public ledger may hold the
derived values below only after the owner/legal gates on ECB and Treasury reuse are cleared.
Input is the ``cpx-macro-snapshot/2`` document written by ``cpx-macro-probe`` (one document
per line in the private store). Raw snapshots stay private.

Point-in-time rules (a value enters a feature only if all hold at the forecast origin):
- the snapshot that carries it was retrieved at or before the origin (``retrieved_at_utc`` is
  read after the last response was received, so it is never earlier than the data it contains;
  schema 1, which stamped it before the requests, is rejected; a later or back-filled snapshot
  is invisible);
- the observation is past its availability time: Treasury date D at D 23:00 UTC; ECB date D at
  the next weekday 13:00 UTC. These times are ASSUMPTIONS, kept as a second guard only: the real
  guard is the retrieval-time rule above, because a snapshot cannot contain a value the source
  has not yet published. Evidence for Treasury: across the 33 real feed entries dated within
  100 h of their feed ``updated`` stamp (and 2,005 entries in 8 yearly feeds), the stamp is
  never earlier than 19.8 h after 00:00 UTC of the observation date, so 23:00 UTC leaves about
  3 h of margin; the stamp is feed metadata, not proof of first publication. For ECB the CSV
  carries no publication time; 13:00 UTC on the next weekday is unverified and a TARGET holiday
  only delays real publication. Tighten both from collector first-seen data once it exists;
- for a date seen in several visible snapshots, the latest visible one wins (the vintage known
  at the origin); the count of changed values is recorded as ``revisions_seen``.
Missing, stale, malformed or out-of-range data gives a status, never a guess or a fill.

ECB ``obs_status``: only ``A`` (normal value) is used. If any ECB observation in the change
window has another status (for example ``E``, estimated) or none, ``ecb_d10y_5d_pp`` stays
null and ``ecb_non_final_obs`` counts them; an earlier value is never substituted. A date the
producer lists in ``missing_dates`` (ECB row without a value) counts the same way. The status
of the latest visible vintage applies. The ECB change is evidence only, so this does not block
the Treasury features.
"""
from __future__ import annotations

import json
from datetime import date, datetime, time, timedelta, timezone
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any, Iterable

FEATURE_SET = "macro-rates-v1"
SCHEMA = "cpx-macro-snapshot/2"   # schema 1 stamped retrieved_at before the requests: rejected
LOOKBACK_OBS = 5          # change over the last 5 published observations
MIN_OBS = LOOKBACK_OBS + 1
MIN_PCT, MAX_PCT = Decimal("-5"), Decimal("30")   # plausible percent-per-annum range
ECB_FINAL_STATUS = "A"


class SnapshotInvalid(ValueError):
    """A snapshot cannot be trusted. Messages are fixed text and never quote a value."""


def _ts(text: Any) -> datetime:
    if not isinstance(text, str):
        raise SnapshotInvalid("timestamp is not text")
    try:
        t = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError as e:
        raise SnapshotInvalid("malformed timestamp") from e
    if t.tzinfo is None:
        raise SnapshotInvalid("timestamp without timezone")
    return t


MALFORMED = {"__malformed__": True}


def read_snapshots(raw_dir: Path) -> list[Any]:
    """One document per line. A line that is not valid UTF-8 JSON becomes a marker that makes
    the whole input invalid (fail closed): a corrupt store is reported, never half-used."""
    rows: list[Any] = []
    for path in sorted(raw_dir.glob("*.jsonl")):
        for line in path.read_bytes().splitlines():
            if not line.strip():
                continue
            try:
                rows.append(json.loads(line.decode("utf-8")))
            except (ValueError, UnicodeDecodeError):
                rows.append(dict(MALFORMED))
    return rows


def _value(text: Any) -> Decimal:
    if not isinstance(text, str):
        raise SnapshotInvalid("value is not text")
    try:
        v = Decimal(text)
    except InvalidOperation as e:
        raise SnapshotInvalid("malformed value") from e
    if not v.is_finite() or not (MIN_PCT <= v <= MAX_PCT):
        raise SnapshotInvalid("value out of range")
    return v


def _day(text: Any) -> date:
    try:
        return date.fromisoformat(text)  # type: ignore[arg-type]
    except (TypeError, ValueError) as e:
        raise SnapshotInvalid("malformed observation date") from e


def available_at(source: str, d: date) -> datetime:
    """UTC time from which an observation dated ``d`` may be used."""
    if source == "U.S. Treasury":
        return datetime.combine(d, time(23, 0), tzinfo=timezone.utc)
    if source == "ECB":
        n = d + timedelta(days=1)
        while n.weekday() >= 5:
            n += timedelta(days=1)
        return datetime.combine(n, time(13, 0), tzinfo=timezone.utc)
    raise SnapshotInvalid("unknown source")


def _opt_text(x: Any) -> None:
    if x is not None and not isinstance(x, str):
        raise SnapshotInvalid("malformed hash field")


def _check_snapshot(s: Any) -> None:
    """Validate the whole structure so later code can index it safely."""
    if not isinstance(s, dict) or s.get("schema") != SCHEMA:
        raise SnapshotInvalid("unexpected schema")
    _ts(s.get("retrieved_at_utc"))
    series = s.get("series")
    if not isinstance(series, list):
        raise SnapshotInvalid("series missing")
    for ser in series:
        if not isinstance(ser, dict):
            raise SnapshotInvalid("malformed series")
        if not isinstance(ser.get("source"), str) or not isinstance(ser.get("tenor"), str):
            raise SnapshotInvalid("malformed series identity")
        _opt_text(ser.get("raw_response_sha256"))
        if not isinstance(ser.get("missing_dates", []), list):
            raise SnapshotInvalid("malformed missing dates")
        obs = ser.get("observations")
        if not isinstance(obs, list):
            raise SnapshotInvalid("observations missing")
        for ob in obs:
            if not isinstance(ob, dict):
                raise SnapshotInvalid("malformed observation")
            _opt_text(ob.get("raw_response_sha256"))


def _series(snapshot: dict[str, Any], source: str, tenor: str) -> list[dict[str, Any]]:
    out = [x for x in snapshot["series"]
           if isinstance(x, dict) and x.get("source") == source and x.get("tenor") == tenor]
    if len(out) > 1:
        raise SnapshotInvalid("duplicate series")
    return out[0]["observations"] if out else []


def _vintage(snapshots: list[dict[str, Any]], origin: datetime, source: str,
             tenor: str) -> tuple[list[tuple[date, Decimal, str]], int, set[date]]:
    """Usable (date, value, response sha) at the origin, oldest first, the revision count and
    the dates whose latest visible vintage is not a final ECB value."""
    visible = sorted((s for s in snapshots if _ts(s["retrieved_at_utc"]) <= origin),
                     key=lambda s: _ts(s["retrieved_at_utc"]))
    best: dict[date, tuple[Decimal, str]] = {}
    revisions = 0
    non_final: set[date] = set()
    for snap in visible:
        seen: set[date] = set()
        for series in snap["series"]:
            if series.get("source") == source and series.get("tenor") == tenor:
                for text in series.get("missing_dates", []):
                    d = _day(text)
                    seen.add(d)
                    if available_at(source, d) <= origin:
                        non_final.add(d)
        sha = ""
        for series in snap["series"]:
            if series.get("source") == source and series.get("tenor") == tenor:
                sha = series.get("raw_response_sha256") or ""
        for ob in _series(snap, source, tenor):
            d = _day(ob.get("observation_date"))
            if d in seen:
                raise SnapshotInvalid("duplicate observation date")
            seen.add(d)
            v = _value(ob.get("value"))
            if available_at(source, d) > origin:
                continue
            osha = ob.get("raw_response_sha256") or sha
            if d in best and best[d][0] != v:
                revisions += 1
            best[d] = (v, osha)
            if source == "ECB" and ob.get("obs_status") != ECB_FINAL_STATUS:
                non_final.add(d)
            else:
                non_final.discard(d)
    return [(d, best[d][0], best[d][1]) for d in sorted(best)], revisions, non_final


def _change(obs: list[tuple[date, Decimal, str]]) -> float:
    return round(float(obs[-1][1] - obs[-1 - LOOKBACK_OBS][1]), 4)


def features(snapshots: Iterable[Any], origin_ms: int) -> dict[str, Any]:
    """Derived features at an origin. Never raises on bad data: returns a status instead."""
    origin = datetime.fromtimestamp(origin_ms / 1000, tz=timezone.utc)
    base: dict[str, Any] = {
        "feature_set": FEATURE_SET, "origin_ms": origin_ms, "status": "OK",
        "d10y_5d_pp": None, "spread_10y2y_pp": None, "d_spread_5d_pp": None,
        "ecb_d10y_5d_pp": None, "ecb_non_final_obs": 0, "latest_obs_date": None, "age_days": None,
        "n_obs": 0, "revisions_seen": 0, "ust_10y_sha256": None, "ust_2y_sha256": None,
    }
    try:
        snaps = list(snapshots)
        for s in snaps:
            _check_snapshot(s)
        ten, r10, _ = _vintage(snaps, origin, "U.S. Treasury", "10Y")
        two, r2, _ = _vintage(snaps, origin, "U.S. Treasury", "2Y")
        ecb, re_, ecb_non_final = _vintage(snaps, origin, "ECB", "10Y")
    except SnapshotInvalid as e:
        return {**base, "status": "SNAPSHOT_INVALID", "invalid_reason": str(e)}
    base["revisions_seen"] = r10 + r2 + re_
    two_by_date = {d: v for d, v, _ in two}
    both = [(d, v, h) for d, v, h in ten if d in two_by_date]
    base["n_obs"] = len(both)
    if len(both) < MIN_OBS:
        return {**base, "status": "INSUFFICIENT_HISTORY"}
    spreads = [(d, v - two_by_date[d], h) for d, v, h in both]
    last = both[-1][0]
    base.update({
        "d10y_5d_pp": _change(both),
        "spread_10y2y_pp": round(float(spreads[-1][1]), 4),
        "d_spread_5d_pp": _change(spreads),
        "latest_obs_date": last.isoformat(),
        "age_days": (origin.date() - last).days,
        "ust_10y_sha256": both[-1][2] or None,
        "ust_2y_sha256": next((h for d, _, h in two if d == last), None) or None,
    })
    if len(ecb) >= MIN_OBS:
        # Counts from the start of the window, so a newer missing date blocks it too.
        base["ecb_non_final_obs"] = sum(d >= ecb[-MIN_OBS][0] for d in ecb_non_final)
        if not base["ecb_non_final_obs"]:
            base["ecb_d10y_5d_pp"] = _change(ecb)
    return base
