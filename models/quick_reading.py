"""Puts the words of the quick reading (owner decision 232) into `summary.json` as `readings`, where the Muse AI reads them.

    python -m models.quick_reading <ledger>

`models/quick_reading.js` makes them with the page's own rules from public prices of Hyperliquid. No forecast reads them, and
no price list is stored. Without an answer the part is missing, and the page shows its own words.
"""
from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path


def run(root: Path, command: tuple[str, ...] = ("node", str(Path(__file__).with_name("quick_reading.js")))) -> bool:
    path = root / "summary.json"
    summary = json.loads(path.read_text())
    summary.pop("readings", None)
    words = {}
    try:
        done = subprocess.run(command, capture_output=True, text=True, timeout=50)
        print(done.stderr.strip()[-500:], file=sys.stderr)
        words = json.loads(done.stdout) if done.returncode == 0 else {}
    except (OSError, ValueError, subprocess.TimeoutExpired) as e:
        print(f"quick reading: no words ({type(e).__name__})", file=sys.stderr)
    good = bool(words.get("coins"))
    if good:
        summary["readings"] = words
    path.write_text(json.dumps(summary, ensure_ascii=False, indent=2, allow_nan=False) + "\n")
    return good


if __name__ == "__main__":
    sys.exit(0 if run(Path(sys.argv[1])) else 1)
