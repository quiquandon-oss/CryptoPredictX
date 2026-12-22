#!/usr/bin/env python3
"""Estimate Cloudflare Pages build volume from GitHub push events (QUI-67).

Read-only. Standard library only. Builds nothing and changes no setting.

Why this exists: the agents' Cloudflare token cannot read Pages deployments, so
the deployment list is not available to them. GitHub push events are. Each push
to a non-ledger branch normally makes one Pages build, but the events feed is
incomplete (it keeps about 300 events). Measured on 20 Dec 2026, the feed held
about 112 pushes where the dashboard listed 197 deployments, a ratio of about
1.8. The ratio is a calibration constant, not a fact: pass --factor to change
it, and replace it with a real dashboard count whenever one is available.

Usage
  gh api -X GET "repos/OWNER/REPO/events?per_page=100&page=1" > ev1.json   (pages 1-3)
  python3 scripts/pages_push_budget.py ev1.json ev2.json ev3.json [--factor 1.8]
"""
import argparse
import collections
import datetime as dt
import json
import sys

LEDGER = "ledger"
MONTH_DAYS = 30
TARGET = 450  # 10% under the documented Free limit of 500 builds per month


def load_events(paths):
    events = []
    for p in paths:
        with open(p, encoding="utf-8") as fh:
            data = json.load(fh)
        if not isinstance(data, list):
            raise ValueError(f"{p}: expected a JSON list of events")
        events.extend(data)
    return events


def parse_ts(event):
    """Return the event's UTC datetime, or None when missing or malformed."""
    raw = event.get("created_at")
    if not isinstance(raw, str):
        return None
    try:
        return dt.datetime.fromisoformat(raw.replace("Z", "+00:00"))
    except ValueError:
        return None


def feed_bounds(events):
    """(oldest, newest) over ALL parseable events, or None with fewer than two.

    Deliberate choice: the denominator is the time the feed covers, not the
    time between the first and last push. The feed returns the newest events of
    every type, so a quiet stretch with only comments is real coverage with no
    builds in it. Bounding by pushes alone would drop that stretch and
    overstate the rate. Fewer than two timestamps, or a zero span, give no
    projection (None) instead of an artificial tiny span.
    """
    stamps = [t for t in (parse_ts(e) for e in events) if t is not None]
    if len(stamps) < 2:
        return None
    lo, hi = min(stamps), max(stamps)
    return (lo, hi) if hi > lo else None


def non_ledger_pushes(events):
    """Return (utc_date, branch) for each PushEvent not on the ledger branch."""
    out = []
    for e in events:
        if e.get("type") != "PushEvent":
            continue
        ref = (e.get("payload") or {}).get("ref", "")
        branch = ref.removeprefix("refs/heads/")
        if not branch or branch == LEDGER:
            continue
        when = parse_ts(e)
        if when is None:
            continue
        out.append((when.strftime("%Y-%m-%d"), branch))
    return out


def recent_projection(events, factor, days):
    """Monthly projection from the last `days` days of the feed only."""
    bounds = feed_bounds(events)
    if bounds is None or days <= 0:
        return None
    hi = bounds[1]
    lo = hi - dt.timedelta(days=days)
    n = 0
    for e in events:
        when = parse_ts(e)
        if e.get("type") != "PushEvent" or when is None:
            continue
        branch = (e.get("payload") or {}).get("ref", "").removeprefix("refs/heads/")
        if branch and branch != LEDGER and lo <= when <= hi:
            n += 1
    return n * factor / days * MONTH_DAYS


def summarise(events, factor):
    pushes = non_ledger_pushes(events)
    per_day = collections.Counter(d for d, _ in pushes)
    per_branch = collections.Counter(b for _, b in pushes)
    bounds = feed_bounds(events)
    span_days = (bounds[1] - bounds[0]).total_seconds() / 86400 if bounds else None
    total = len(pushes)
    est_builds = total * factor
    rate = est_builds / span_days if span_days else None
    return {
        "factor": factor,
        "feed_span_days": span_days,
        "non_ledger_pushes": total,
        "estimated_builds": est_builds,
        "per_day_pushes": dict(sorted(per_day.items())),
        "top_branches": per_branch.most_common(5),
        "monthly_projection": rate * MONTH_DAYS if rate is not None else None,
    }


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("events", nargs="+", help="GitHub events JSON files")
    ap.add_argument("--recent-days", type=float, default=2.0,
                    help="window for the recent-rate projection (default 2)")
    ap.add_argument("--factor", type=float, default=1.8,
                    help="builds per feed push (calibration, default 1.8)")
    args = ap.parse_args(argv)
    events = load_events(args.events)
    r = summarise(events, args.factor)
    print(f"feed span (days): {r['feed_span_days']:.2f}" if r["feed_span_days"] else
          "feed span: not computable (fewer than two valid timestamps)")
    print(f"non-ledger pushes: {r['non_ledger_pushes']}; factor {r['factor']}; "
          f"estimated builds {r['estimated_builds']:.0f}")
    for d, n in r["per_day_pushes"].items():
        print(f"  {d}: {n} pushes -> about {n * r['factor']:.0f} builds")
    print("top branches by pushes:", r["top_branches"])
    if r["monthly_projection"] is not None:
        flag = "OVER target" if r["monthly_projection"] > TARGET else "within target"
        print(f"average projection per {MONTH_DAYS} days: {r['monthly_projection']:.0f} "
              f"(target <= {TARGET}): {flag}")
    rp = recent_projection(events, args.factor, args.recent_days)
    if rp is not None:
        flag = "OVER target" if rp > TARGET else "within target"
        print(f"recent-rate projection (last {args.recent_days:g} days, per {MONTH_DAYS} days): "
              f"{rp:.0f} (target <= {TARGET}): {flag}")
    print("This is an estimate from push events, not a Cloudflare deployment count.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
