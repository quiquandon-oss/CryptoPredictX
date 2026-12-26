"""Puts the words of the quick reading (owner decision 232) into `summary.json` as `readings`, where the Muse AI reads them.

    python -m models.quick_reading <ledger>

`models/quick_reading.js` makes them with the page's own rules from public prices of Hyperliquid. No forecast reads them, and
no price list is stored. Without an answer the part is missing, and the page shows its own words.
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path


def replace(path: Path, text: str) -> None:
    """All or nothing: a stopped write leaves the old file. The new file waits beside the ledger folder, on the same disk and
    not inside: a file left there by a stopped run would be refused by the ledger check and block the whole hour."""
    fd, name = tempfile.mkstemp(prefix="summary-", dir=path.resolve().parent.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(text)
            f.flush()
            os.fsync(f.fileno())
        os.chmod(name, path.stat().st_mode & 0o777)
        os.replace(name, path)
    except BaseException:
        os.unlink(name)
        raise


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
    replace(path, json.dumps(summary, ensure_ascii=False, indent=2, allow_nan=False) + "\n")
    return good


if __name__ == "__main__":
    sys.exit(0 if run(Path(sys.argv[1])) else 1)
