"""Downloads the files of the G5 history test (docs/g5-pass-mark-v5.md, sections 2 and 2a). Run by hand, never by a workflow.

    python research/g5_data.py <folder> [prices|sources]                  up to 31 Dec 2023
    python research/g5_data.py <folder> --open-sealed                     1 Jan 2024 to 18 Dec 2026, after the freeze only

The sealed files go to `<folder>/sealed`, as one complete set and only once. The development files never change.
Whole-history files of a provider are cut in memory: rows outside the asked period are never written or shown.
Needs xlrd for the world tension file.
"""
from __future__ import annotations

import csv
import datetime as dt
import hashlib
import io
import json
import shutil
import sys
import time
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
UTC = dt.timezone.utc
STEP = 900
CM = "https://community-api.coinmetrics.io/v4/timeseries/asset-metrics"
MAX_LATE = 10                    # days between the last row of a file and the end of the asked period


def get(url: str) -> bytes:
    for wait in (1, 3, 8, 20, 0):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "research"}), timeout=60) as r:
                return r.read()
        except urllib.error.HTTPError as e:
            if e.code not in (429, 500, 502, 503, 504) or not wait:
                raise
        except (urllib.error.URLError, TimeoutError, ConnectionError):
            if not wait:
                raise
        time.sleep(wait)
    raise RuntimeError("no answer")


def table(url: str) -> list[dict[str, str]]:
    return list(csv.DictReader(io.StringIO(get(url).decode("utf-8-sig"))))


def seconds(day: str) -> int:
    return int(dt.datetime.fromisoformat(day + "T00:00+00:00").timestamp())


def bitstamp(first: str, last: str) -> list[tuple]:
    """[open time in ms, close, volume]. 1,000 bars in one call."""
    end = seconds(last) + 86_400

    def part(a: int) -> list[tuple]:
        b = min(a + 999 * STEP, end - STEP)
        rows = json.loads(get(f"https://www.bitstamp.net/api/v2/ohlc/btcusd/?step={STEP}&limit=1000&start={a}&end={b}"))["data"]["ohlc"]
        return [(int(x["timestamp"]) * 1000, x["close"], x["volume"]) for x in rows if a <= int(x["timestamp"]) <= b]
    with ThreadPoolExecutor(3) as pool:
        return sorted({x for p in pool.map(part, range(seconds(first), end, 1000 * STEP)) for x in p})


def ecb(first: str, last: str) -> dict[str, list]:
    rows = table(f"https://data-api.ecb.europa.eu/service/data/EXR/D.USD.EUR.SP00.A?startPeriod={first}&endPeriod={last}&format=csvdata")
    return {"eurusd": [(r["TIME_PERIOD"], r["OBS_VALUE"]) for r in rows]}


def treasury(first: str, last: str) -> dict[str, list]:
    out: dict[str, list] = {"y2": [], "y10": []}
    for y in range(int(first[:4]), int(last[:4]) + 1):
        for r in table("https://home.treasury.gov/resource-center/data-chart-center/interest-rates/daily-treasury-rates.csv/"
                       f"{y}/all?type=daily_treasury_yield_curve&field_tdr_date_value={y}&page&_format=csv"):
            m, d, yy = r["Date"].split("/")
            out["y2"].append((f"{yy}-{m}-{d}", r["2 Yr"]))
            out["y10"].append((f"{yy}-{m}-{d}", r["10 Yr"]))
    return out


def tension(first: str, last: str) -> dict[str, list]:
    import xlrd
    s = xlrd.open_workbook(file_contents=get("https://www.matteoiacoviello.com/gpr_files/data_gpr_daily_recent.xls")).sheet_by_index(0)
    h = s.row_values(0)
    days = [str(int(s.cell_value(r, h.index("DAY")))) for r in range(1, s.nrows)]
    return {"gpr": [(f"{d[:4]}-{d[4:6]}-{d[6:]}", s.cell_value(r, h.index("GPRD"))) for r, d in enumerate(days, 1)]}


def coin_metrics(asset: str, names: dict[str, str]):
    def read(first: str, last: str) -> dict[str, list]:
        out = {}
        for name, metric in names.items():
            a = json.loads(get(f"{CM}?assets={asset}&metrics={metric}&frequency=1d&start_time={first}&end_time={last}&page_size=10000"))
            if a.get("next_page_token"):
                raise SystemExit(f"{name}: the answer has more than one page")
            out[name] = [(r["time"][:10], r.get(metric)) for r in a["data"]]
        return out
    return read


SOURCES = [ecb, treasury, tension, coin_metrics("usdt", {"usdt_cap": "CapMrktCurUSD"}), coin_metrics("btc", {"btc_day": "PriceUSD"})]


def save(folder: Path, name: str, rows: list[tuple]) -> str:
    path = folder / f"{name}.csv"
    with path.open("w", newline="") as f:
        csv.writer(f, lineterminator="\n").writerows(rows)
    return f"{path.name}: {len(rows)} rows, {rows[0][0]} to {rows[-1][0]}, sha256 {hashlib.sha256(path.read_bytes()).hexdigest()}"


def download(folder: Path, what: list[str], sealed: bool) -> None:
    folder.mkdir(parents=True, exist_ok=True)
    last = "2026-12-18" if sealed else "2023-12-31"
    if "prices" in what:
        print(save(folder, "bitstamp", bitstamp("2024-01-01" if sealed else "2018-01-01", last)), flush=True)
    if "sources" in what:
        first = "2024-01-01" if sealed else "2012-01-01"
        for read in SOURCES:
            for name, rows in read(first, last).items():
                clean = sorted({d: v for d, v in rows if first <= d <= last and v not in (None, "")}.items())
                if not clean or (dt.date.fromisoformat(last) - dt.date.fromisoformat(clean[-1][0])).days > MAX_LATE:
                    raise SystemExit(f"{name}: the file of the provider ends too early: {clean[-1][0] if clean else 'no row'}")
                print(save(folder, name, clean), flush=True)


def main(argv: list[str]) -> int:
    folder = Path(argv[1])
    what = [a for a in argv[2:] if not a.startswith("--")] or ["prices", "sources"]
    if "--open-sealed" not in argv:
        download(folder, what, False)
        return 0
    from research import g5_test
    g5_test.same_files(folder, g5_test.frozen())
    done, part = folder / "sealed", folder / "sealed.part"
    if done.exists():
        raise SystemExit("the sealed files exist already")
    if len(what) != 2:
        raise SystemExit("the sealed period is downloaded as one set")
    shutil.rmtree(part, ignore_errors=True)                  # left by a download that stopped; it was never used
    download(part, what, True)
    (part / "sha256.json").write_text(json.dumps({f"{n}.csv": g5_test.sha(part / f"{n}.csv") for n in g5_test.names()}, indent=1) + "\n")
    part.rename(done)                                        # one step: the set is complete or it does not exist
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
