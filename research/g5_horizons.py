"""Look at 1, 7 and 30 days on development data only (owner decision 148). An observation: no pass mark, no claim, no live use.

    python research/g5_horizons.py <folder>        <folder> holds the files of research/g5_data.py up to 31 Dec 2023

Labels, baselines and models are those of docs/g5-pass-mark-v5.md with another horizon. For 7 and 30 days the band uses the
volatility of the last 7 or 30 days and a training window of 365 days. The penalty and the reference are the best ones on these
same years, so every gain is a little too good.
"""
from __future__ import annotations

import json
import math
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from models import g5_history as g  # noqa: E402
from models import g5_inputs as gi  # noqa: E402
from research import g5_test  # noqa: E402

BLOCK = {1: 14 * 4, 7: 28 * 4, 30: 90 * 4}        # 6-hour steps


def look(h: g.History, inputs: np.ndarray) -> dict:
    x = h.features("M1")
    sets = {"M1 without calendar": x[:, :7], "M1": x, "M3": np.column_stack([x, inputs])}
    base = {b: g.baseline(h, b) for b in g.BASELINES}
    tried = {(m, l2): g._smooth(g.walk_forward(h, v, h.label, 3, l2)) for m, v in sets.items() for l2 in g.L2_GRID}
    use = h.label >= 0
    for p in [*base.values(), *tried.values()]:
        use = use & ~np.isnan(p).any(1)
    y = np.where(use, h.label, -1)
    span = slice(np.flatnonzero(use)[0], np.flatnonzero(use)[-1] + 1)
    loss = {k: g.log_loss(p, y)[span] for k, p in {**base, **tried}.items()}
    mean = {k: float(np.nanmean(v)) for k, v in loss.items()}
    ref = min(base, key=mean.get)
    out = {"origins": int(use.sum()), "separate_outcomes": int(use.sum()) // (4 * h.days), "reference": ref,
           "baselines": {b: round(mean[b], 5) for b in base}, "models": {}}
    for m in sets:
        best = min((k for k in tried if k[0] == m), key=mean.get)
        gain, se, _ = g.bootstrap(loss[ref] - loss[best], BLOCK[h.days])
        dg, dse, _ = g.bootstrap(math.log(2) - g.direction_loss(tried[best], y)[span], BLOCK[h.days])
        out["models"][m] = {"penalty": best[1], "gain_percent": round(100 * gain / mean[ref], 2), "error_percent": round(100 * se / mean[ref], 2),
                            "direction_gain_percent": round(100 * dg / math.log(2), 2), "direction_error_percent": round(100 * dse / math.log(2), 2)}
    return out


def main(argv: list[str]) -> int:
    h, _, inputs, _ = g5_test.read(Path(argv[1]), False)
    print(json.dumps({f"{d} days": look(h if d == 1 else g.History(h.close, g.DEV_START, d), inputs) for d in (1, 7, 30)}, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
