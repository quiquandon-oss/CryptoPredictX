"""Makes the yearly settings of `models/model_one.py` (docs/model-one-live.md). Run by hand, never by a workflow.

    python research/fit_model_one.py <g5 data folder> <year> [--write]

The recipe is the one of the history test, unchanged: fit on 1 January of the year, on every origin whose outcome ended
before that date, with the frozen penalty. Prices after 18 Dec 2026 are read from Bitstamp into `<folder>/after-<year>.csv`.
"""
from __future__ import annotations

import datetime as dt
import hashlib
import json
import sys
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from models import g5_history as g  # noqa: E402
from models.model_one import SETTINGS  # noqa: E402
from research import g5_data  # noqa: E402

LAST = dt.date(2026, 12, 18)      # end of the files of the history test
UTC = dt.timezone.utc


def fit(h: g.History, year: int, l2: float) -> dict[str, object]:
    """The same training rows as `g5_history.walk_forward` for this year."""
    first, t, out = g.ms(dt.datetime(year, 1, 1, tzinfo=UTC)), h.ends[h.origins], {}
    calm = np.where(h.label < 0, -1, (h.label == g.NEUTRAL).astype(int))
    for name, y, classes, penalty in (("M1", h.label, 3, l2), ("B3", calm, 2, 1.0)):
        x = h.features(name)
        train = np.isfinite(x).all(1) & (y >= 0) & (t + h.steps * g.BAR < first)
        m = g.Logistic(penalty, classes).fit(x[train], y[train])
        out[name] = {"mean": m.mean.tolist(), "sd": m.sd.tolist(), "w": m.w.tolist(), "rows": int(train.sum())}
    return out


def main(argv: list[str]) -> int:
    folder, year = Path(argv[1]), int(argv[2])
    end = dt.datetime(year, 1, 1, tzinfo=UTC)
    paths = [folder / "bitstamp.csv", folder / "sealed" / "bitstamp.csv"]
    if end.date() > LAST + dt.timedelta(days=1):
        if dt.datetime.now(UTC) < end:
            raise SystemExit("this year has not started")
        after = folder / f"after-{year}.csv"
        if not after.exists():
            g5_data.save(folder, after.stem, g5_data.bitstamp((LAST + dt.timedelta(days=1)).isoformat(), (end.date() - dt.timedelta(days=1)).isoformat()))
        paths.append(after)
    close, missing = g.load(paths, g.DEV_START, end, sealed=True)
    if np.isnan(close[-30 * g.DAY:]).mean() > .01 or missing > .01:
        raise SystemExit("too many prices are missing")
    l2 = json.loads((ROOT / "docs" / "g5-settings.json").read_text())["l2"]["M1"]
    made = {**fit(g.History(close, g.DEV_START), year, l2), "files": {p.name if p.parent == folder else "sealed/" + p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in paths}}
    print(year, "rows", made["M1"]["rows"], made["B3"]["rows"], "missing", round(missing, 5))
    if "--write" in argv:
        old = json.loads(SETTINGS.read_text()) if SETTINGS.exists() else {"version": "m1-g5v5.3", "fits": {}}
        if str(year) in old["fits"]:
            raise SystemExit("this year is already fixed")
        old["fits"][str(year)] = made
        SETTINGS.write_text(json.dumps(old, separators=(",", ":")) + "\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
