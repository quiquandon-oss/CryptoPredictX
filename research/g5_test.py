"""The G5 history test, step by step (docs/g5-pass-mark-v5.md). Run by hand, never by a workflow.

    python research/g5_test.py <folder> coverage                      counts only, no score
    python research/g5_test.py <folder> development                   2018 to 2023: writes docs/g5-settings.json
    python research/g5_test.py <folder> timesfm --open-sealed         TimesFM quantiles from 2 Oct 2025
    python research/g5_test.py <folder> final --open-sealed           one time only: writes docs/g5-final-result.json

<folder> holds the files of research/g5_data.py. The two sealed steps refuse to run before the freeze is committed.
"""
from __future__ import annotations

import csv
import datetime as dt
import hashlib
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from models import g5_history as g  # noqa: E402
from models import g5_inputs as gi  # noqa: E402

SETTINGS, RESULT, GAINS = (ROOT / "docs" / f"g5-{n}.json" for n in ("settings", "final-result", "final-gains"))
FROZEN = ["docs/g5-pass-mark-v5.md", "docs/g5-settings.json", "models/g5_history.py", "models/g5_inputs.py", "models/challengers.py",
          "models/worker/worker.py", "models/worker/contract.py", "models/worker/requirements.lock.linux-amd64",
          "research/g5_data.py", "research/g5_test.py"]
UTC = dt.timezone.utc
END = dt.datetime(2026, 12, 19, tzinfo=UTC)                  # the last bar closes here
SCORED = dt.datetime(2019, 1, 1, tzinfo=UTC)                 # first origin with every development forecast
M2_START = dt.datetime(2025, 10, 2, tzinfo=UTC)
WEIGHTS = "2f776efe6245e42b24bc4153ffdf61810140210e4bd3b01fb21f7aa779ab6ce8"
MAX_MISSING = 0.005
DAY_DIFF, DAY_SHARE, DAY_MAX = 0.02, 0.02, 0.10      # control price: at most 2% of the days may differ by more than 2%, none by 10%


def sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def frozen() -> dict:
    """The settings, only if every frozen file is committed without a later change."""
    if not SETTINGS.exists():
        raise SystemExit("the sealed period is closed: no settings are frozen")
    for cmd in (["ls-files", "--error-unmatch", *FROZEN], ["diff", "--quiet", "HEAD", "--", *FROZEN]):
        if subprocess.run(["git", "-C", str(ROOT), *cmd], capture_output=True).returncode:
            raise SystemExit("the sealed period is closed: a frozen file is not committed")
    s = json.loads(SETTINGS.read_text())
    changed = [f for f, h in s["code"].items() if sha(ROOT / f) != h]
    if changed:
        raise SystemExit(f"the sealed period is closed: changed after the settings were written: {changed}")
    return s


def names() -> list[str]:
    return ["bitstamp", "btc_day", *gi.SOURCES]


def control(close: np.ndarray, day_price: np.ndarray) -> dict[str, float]:
    """The last close of each UTC day against the independent daily close. It stops the test; it never changes a price."""
    first = (g.DEV_START.date() - gi.FIRST_DAY).days
    diff = np.abs(close[g.DAY - 1::g.DAY] / day_price[first:first + len(close) // g.DAY] - 1)
    out = {"days": int((~np.isnan(diff)).sum()), "share_over_2_percent": float(np.nanmean(diff[~np.isnan(diff)] > DAY_DIFF)),
           "largest": float(np.nanmax(diff))}
    if out["days"] < 0.99 * len(diff) or out["share_over_2_percent"] > DAY_SHARE or out["largest"] > DAY_MAX:
        raise SystemExit(f"the prices do not agree with the control price: {out}")
    return out


def read(folder: Path, sealed: bool) -> tuple[g.History, dict, np.ndarray, dict[str, float]]:
    end = END if sealed else g.SEALED_START
    files = lambda n: [folder / f"{n}.csv", *([folder / "sealed" / f"{n}.csv"] if sealed else [])]
    close, missing = g.load(files("bitstamp"), g.DEV_START, end, sealed)
    h = g.History(close, g.DEV_START)
    last = (end - dt.timedelta(days=1)).date()
    raw = {k: gi.read_daily(files(k), last) for k in gi.SOURCES}
    inputs, empty = gi.source_inputs(raw, h.ends[h.origins])
    return h, {"missing_bars": missing, "control": control(close, gi.read_daily(files("btc_day"), last))}, inputs, empty


def mean_loss(p: np.ndarray, y: np.ndarray, use: np.ndarray) -> float:
    return float(np.nanmean(g.log_loss(p, np.where(use, y, -1))))


def choose(h: g.History, inputs: np.ndarray) -> dict:
    """Penalty of M1 and M3 and the reference baseline: lowest mean log loss 2019 to 2023 on the same origins."""
    base = {b: g.baseline(h, b) for b in g.BASELINES}
    tried = {"M1": {l2: g.m1(h, l2) for l2 in g.L2_GRID}, "M3": {l2: gi.m3(h, inputs, l2) for l2 in g.L2_GRID}}
    use = (h.ends[h.origins] >= g.ms(SCORED)) & (h.label >= 0)
    for p in [*base.values(), *(p for t in tried.values() for p in t.values())]:
        use &= ~np.isnan(p).any(1)
    loss = {b: mean_loss(p, h.label, use) for b, p in base.items()}
    grid = {m: {str(l2): mean_loss(p, h.label, use) for l2, p in t.items()} for m, t in tried.items()}
    # a tie goes to the simpler choice: the lower baseline number, the stronger penalty
    return {"reference": min(loss, key=lambda b: (loss[b], b)), "origins": int(use.sum()), "baseline_loss": loss, "penalty_loss": grid,
            "l2": {m: float(min(t, key=lambda k: (t[k], -float(k)))) for m, t in grid.items()}}


def coverage(folder: Path) -> dict:
    """How much data is there. No score, no forecast."""
    h, prices, inputs, _ = read(folder, False)
    use = h.ends[h.origins] >= g.ms(SCORED)
    ready = {"label": h.label >= 0, "M1 inputs": np.isfinite(h.features("M1")).all(1),
             "TimesFM context": np.array([gi.context(h.close, i) is not None for i in h.origins])}
    return {**prices, "origins_2019_2023": int(use.sum()),
            "share_ready": {k: round(float(v[use].mean()), 4) for k, v in ready.items()},
            "share_source_is_0": [round(float(x), 4) for x in (inputs[use] == 0).mean(0)]}


def development(folder: Path) -> dict:
    h, prices, inputs, _ = read(folder, False)
    if prices["missing_bars"] > MAX_MISSING:
        raise SystemExit("too many missing bars for 15-minute prices")
    out = {**choose(h, inputs), **prices, "files": {f"{n}.csv": sha(folder / f"{n}.csv") for n in names()},
           "code": {f: sha(ROOT / f) for f in FROZEN if f != "docs/g5-settings.json"}}
    SETTINGS.write_text(json.dumps(out, indent=1) + "\n")
    return out


def same_files(folder: Path, s: dict) -> None:
    bad = [n for n, x in s["files"].items() if sha(folder / n) != x]
    if bad:
        raise SystemExit(f"development files differ from the frozen ones: {bad}")


def sealed_files(folder: Path) -> dict[str, str]:
    """The checksums of the one sealed download; every file must still be the same."""
    record = folder / "sealed" / "sha256.json"
    if not record.exists():
        raise SystemExit("the sealed files are not complete")
    s = json.loads(record.read_text())
    if set(s) != {f"{n}.csv" for n in names()} or any(sha(folder / "sealed" / n) != x for n, x in s.items()):
        raise SystemExit("the sealed files have changed")
    return s


def write_once(path: Path, text: str) -> None:
    """Never replaces a file, and never leaves a half one under the final name."""
    part = path.with_name(path.name + ".part")
    part.write_text(text)
    os.link(part, path)
    part.unlink()


def timesfm_origins(h: g.History) -> list[int]:
    return [int(i) for i in h.origins[h.ends[h.origins] >= g.ms(M2_START)] if gi.context(h.close, i) is not None]

def timesfm(folder: Path) -> dict:
    """One call per origin with the live loader, so batching cannot change a number. Never replaces a finished run."""
    done, part = folder / "timesfm", folder / "timesfm.part"
    if done.exists():
        raise SystemExit("the TimesFM run exists already")
    from huggingface_hub import hf_hub_download
    from models.worker import worker as w
    if sha(Path(hf_hub_download(w.TIMESFM_CHECKPOINT, "model.safetensors", revision=w.TIMESFM_REVISION))) != WEIGHTS:
        raise SystemExit("the weight file of TimesFM is not the frozen one")
    run = w.ModelRuntime()
    if "timesfm" in run.load_errors:
        raise SystemExit(run.load_errors["timesfm"])
    h, *_ = read(folder, True)
    rows = []
    for i in timesfm_origins(h):
        c = gi.context(h.close, i)
        asset = {"symbol": "BTC", "candles": [{"close": float(x)} for x in c]}
        rows.append([int(h.ends[i]), *run._timesfm_quantiles([asset], {"BTC": float(np.log(c[-1]))})[("BTC", "24h")]])
    shutil.rmtree(part, ignore_errors=True)
    part.mkdir()
    (part / "quantiles.csv").write_text("".join(",".join(map(repr, r)) + "\n" for r in rows))
    out = {**timesfm_basis(folder), "origins": len(rows), "quantiles_sha256": sha(part / "quantiles.csv"), "versions": run.versions}
    (part / "record.json").write_text(json.dumps(out, indent=1) + "\n")
    part.rename(done)                                        # quantiles and record appear together
    return out


def timesfm_basis(folder: Path) -> dict[str, str]:
    """What a TimesFM run rests on: the weight file, the frozen settings (with the code) and the sealed set."""
    return {"weights_sha256": WEIGHTS, "settings_sha256": sha(SETTINGS), "sealed_set_sha256": sha(folder / "sealed" / "sha256.json")}


def timesfm_run(folder: Path) -> tuple[Path, dict]:
    """The quantiles, only if they are the unchanged output of a finished run on this freeze and this sealed set."""
    path, record = folder / "timesfm" / "quantiles.csv", folder / "timesfm" / "record.json"
    if not record.exists():
        raise SystemExit("there is no finished TimesFM run")
    r = json.loads(record.read_text())
    if any(r.get(k) != v for k, v in {**timesfm_basis(folder), "quantiles_sha256": sha(path)}.items()):
        raise SystemExit("the TimesFM file is not the output of the recorded run")
    return path, r


def periods(h: g.History) -> tuple[dict[str, np.ndarray], dict[str, np.ndarray]]:
    """Which origins are scored for each candidate, and its three parts. An origin counts if its outcome ends by END."""
    t = h.ends[h.origins]
    inside = t + g.H24 * g.BAR <= g.ms(END)
    long, short = inside & (t >= g.ms(g.SEALED_START)), inside & (t >= g.ms(M2_START))
    year = np.array([dt.datetime.fromtimestamp(x / 1000, UTC).year for x in t]) - 2024
    third = np.full(len(t), -1)
    third[short] = np.arange(short.sum()) * 3 // max(1, short.sum())
    return {"M1": long, "M2": short, "M3": long}, {"M1": year, "M2": third, "M3": year}


def judged(h: g.History, inputs: np.ndarray, quantiles: np.ndarray, s: dict) -> dict:
    p1 = g.m1(h, s["l2"]["M1"])
    used, parts = periods(h)
    candidates = {"M1": p1, "M2": gi.m2(p1, gi.timesfm_chances(h, quantiles)), "M3": gi.m3(h, inputs, s["l2"]["M3"])}
    return g.judge(candidates, {b: g.baseline(h, b) for b in g.BASELINES}, s["reference"], h.label, parts, used)


def final(folder: Path, s: dict) -> dict:
    if RESULT.exists():
        raise SystemExit("the final test was already done")
    path, record = timesfm_run(folder)
    h, prices, inputs, empty = read(folder, True)
    q = np.full((len(h.origins), 9), np.nan)
    at = {int(t): j for j, t in enumerate(h.ends[h.origins])}
    with path.open(newline="") as f:
        for row in csv.reader(f):
            q[at[int(row[0])]] = [float(x) for x in row[1:]]
    if set(np.flatnonzero(~np.isnan(q).any(1))) != {at[int(h.ends[i])] for i in timesfm_origins(h)}:
        raise SystemExit("the TimesFM file does not hold every origin")
    result = judged(h, inputs, q, s)
    gains = {m: [None if np.isnan(x) else round(float(x), 9) for x in r.pop("gains")] for m, r in result.items() if r["scored"]}
    out = {"made_at": dt.datetime.now(UTC).isoformat(timespec="seconds"), "settings_sha256": sha(SETTINGS), **prices,
           "share_source_counts_as_0": empty,
           "files": sealed_files(folder), "timesfm_run": record, "result": result}
    write_once(GAINS, json.dumps(gains) + "\n")                     # one per 6-hour step, for the live check
    write_once(RESULT, json.dumps(out, indent=1, default=lambda x: x.item()) + "\n")
    return out


def main(argv: list[str]) -> int:
    folder, step = Path(argv[1]), argv[2]
    if step in ("timesfm", "final"):
        if "--open-sealed" not in argv:
            raise SystemExit("the sealed period is closed")
        s = frozen()
        same_files(folder, s)
        sealed_files(folder)
        out = timesfm(folder) if step == "timesfm" else final(folder, s)
    else:
        out = {"coverage": coverage, "development": development}[step](folder)
    print(json.dumps(out, indent=1, default=lambda x: x.item()))
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
