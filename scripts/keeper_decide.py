"""Decide whether the keeper should start `collect` now.

Reads the GitHub API answer for recent collect runs on stdin and prints one
word: `dispatch` or `wait`, followed by a short reason.

Rules (slot = the current hour's :07, or the previous hour's before :10):
- a collect run is queued or in progress -> wait (never stack runs);
- no run has started since the slot -> dispatch (the scheduler missed it);
- the latest run since the slot failed, was cancelled or timed out -> dispatch,
  at most MAX_RUNS_PER_SLOT runs per slot so a broken collect cannot loop;
- otherwise (it succeeded, or the cap is reached) -> wait.
"""
import json
import sys
from datetime import datetime, timezone

ACTIVE = {"queued", "in_progress", "waiting", "requested", "pending"}
RETRY = {"failure", "cancelled", "timed_out", "startup_failure"}
MAX_RUNS_PER_SLOT = 3


def slot_for(now: int) -> int:
    hour = now - now % 3600
    minute = (now % 3600) // 60
    return hour + 7 * 60 if minute >= 10 else hour - 3600 + 7 * 60


def ts(iso: str) -> int:
    return int(datetime.strptime(iso, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc).timestamp())


def decide(runs: list, now: int) -> tuple:
    slot = slot_for(now)
    if any(r.get("status") in ACTIVE for r in runs):
        return "wait", "collect run in progress"
    since = sorted((r for r in runs if ts(r["created_at"]) >= slot), key=lambda r: r["created_at"])
    if not since:
        return "dispatch", "slot missed"
    last = since[-1]
    if last.get("conclusion") in RETRY:
        if len(since) >= MAX_RUNS_PER_SLOT:
            return "wait", f"retry cap reached ({len(since)} runs, last {last['conclusion']})"
        return "dispatch", f"retry after {last['conclusion']}"
    return "wait", f"slot covered ({last.get('conclusion')})"


def main() -> int:
    now = int(sys.argv[1]) if len(sys.argv) > 1 else int(datetime.now(timezone.utc).timestamp())
    runs = json.load(sys.stdin).get("workflow_runs", [])
    action, reason = decide(runs, now)
    print(action, reason)
    return 0


if __name__ == "__main__":
    sys.exit(main())
