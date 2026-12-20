"""Completion-aware recovery decision for the hourly collect workflow.

The keeper retries only after every observed collect attempt for the current
hourly slot has completed unsuccessfully. A successful completed run satisfies
the slot; queued/running work is never duplicated. The maximum number of
completed attempts is bounded.
"""
from __future__ import annotations

import argparse
import json
from datetime import datetime
from typing import Any


def _epoch(value: Any) -> int | None:
    if not isinstance(value, str):
        return None
    try:
        stamp = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    if stamp.tzinfo is None:
        return None
    return int(stamp.timestamp())


def recovery_decision(
    payload: dict[str, Any], slot_epoch: int, max_attempts: int = 2
) -> tuple[str, int]:
    """Return (complete|wait|dispatch|exhausted, observed attempts)."""
    if max_attempts < 1:
        raise ValueError("max_attempts must be positive")
    runs = payload.get("workflow_runs")
    if not isinstance(runs, list):
        raise ValueError("GitHub response must contain workflow_runs[]")

    active = {"queued", "in_progress", "waiting", "requested", "pending"}
    any_active = False
    slot_runs = []
    for run in runs:
        if not isinstance(run, dict):
            continue
        # Only the production main-branch workflow satisfies the live slot.
        if run.get("head_branch") != "main":
            continue
        # A main run still queued or running blocks a new dispatch whenever it
        # was created: it may complete the slot, and collect is not concurrent.
        if run.get("status") in active:
            any_active = True
        created = _epoch(run.get("created_at"))
        started = _epoch(run.get("run_started_at"))
        if ((created is not None and created >= slot_epoch)
                or (started is not None and started >= slot_epoch)):
            slot_runs.append(run)

    if any(run.get("status") == "completed" and run.get("conclusion") == "success"
           for run in slot_runs):
        return "complete", len(slot_runs)

    if any_active:
        return "wait", len(slot_runs)

    attempts = len([run for run in slot_runs if run.get("status") == "completed"])
    if attempts < max_attempts:
        return "dispatch", attempts
    return "exhausted", attempts


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--slot-epoch", type=int, required=True)
    parser.add_argument("--max-attempts", type=int, default=2)
    args = parser.parse_args()
    try:
        payload = json.load(__import__("sys").stdin)
        decision, attempts = recovery_decision(payload, args.slot_epoch, args.max_attempts)
    except (ValueError, TypeError, json.JSONDecodeError) as exc:
        print(f"keeper recovery decision failed: {exc}", file=__import__("sys").stderr)
        return 2
    print(f"{decision}\t{attempts}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
