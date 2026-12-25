"""Unusual Bitcoin moves, explained by the Muse AI (GitHub issue 98; owner decisions 118 and 119, 25 Dec 2026).

Each hourly run reads the comments of that page, checks each alert against our own prices, appends a good one once to
the public ledger (`context/moves/<YYYY-MM>.jsonl`) and puts the newest alert of the last 24 hours into `summary.json`
as `move`. Collection and one card only: no model reads an alert, and it changes no forecast.

  who      only the Muse app under the owner's GitHub account, and only a comment that was never edited
  test     an alert with `"test": true` is ignored
  price    both prices must fit our own Bitcoin prices of that time; an alert that is newer than our prices waits
  reason   an event after the start of the move is refused. Without the time of the event, a source from before the
           start is needed. The alert then stays, without a reason.

    python -m models.move_alerts run <ledger>
"""
from __future__ import annotations

import csv
import datetime as dt
import json
import os
import re
import sys
from pathlib import Path
from typing import Any, Callable

from models.challengers import INTERVAL_MS, SOURCE
from models.news_recap import LOOKBACK, UTC, Rejected, _http, _number, iso, parse_time, plain

SCHEMA = "cpx-muse-alert/1"
GITHUB_URL = "https://api.github.com/repos/quiquandon-oss/CryptoPredictX/issues/98/comments"
APP, OWNER = "meta-muse-ai", "quiquandon-oss"
TYPES = ("political_threat", "less_tension", "central_bank", "inflation_data", "crypto_praise", "law_or_ban", "hack_or_failure",
         "etf_money", "large_buy_or_sale", "options_expiry", "forced_trades", "bitcoin_technology", "other", "none")
WORDS, DURATIONS = ("words", "decision", "unknown"), ("short", "medium", "long", "unknown")
MIN_MOVE = 3.0                       # %, the alarm of the owner
PRICE_GAP = 0.005                    # Muse reads Kraken, our prices are from Hyperliquid
AROUND_MS = INTERVAL_MS              # our prices of 15 minutes before and after count
SHOW = dt.timedelta(hours=24)
Bars = list[tuple[int, float, float]]  # start, low, high


class TooNew(Exception):
    """Our own prices do not reach the time of the alert yet."""


def _text(v: Any, longest: int, name: str) -> str:
    text = plain(v) if isinstance(v, str) else ""
    if not 0 < len(text) <= longest or not text.isprintable() or re.search(r"https?://|www\.|[\w.+-]+@[\w-]+\.\w", text, re.I):
        raise Rejected(f"bad {name}")
    return text


def _one_of(v: Any, allowed: tuple[str, ...], name: str) -> str:
    if v not in allowed:
        raise Rejected(f"bad {name}")
    return v


def read_bars(root: Path) -> Bars:
    out = []
    for path in sorted((root / "candles" / SOURCE / "BTC/15m").glob("*.csv"))[-2:]:
        with path.open(newline="") as f:
            out += [(int(r["open_time_ms"]), float(r["low"]), float(r["high"])) for r in csv.DictReader(f)]
    return out


def fits(price: float, at: dt.datetime, bars: Bars) -> bool:
    t = int(at.timestamp() * 1000)
    near = [b for b in bars if b[0] <= t + AROUND_MS and b[0] + INTERVAL_MS >= t - AROUND_MS]
    return bool(near) and min(b[1] for b in near) * (1 - PRICE_GAP) <= price <= max(b[2] for b in near) * (1 + PRICE_GAP)


def parse(body: str, posted: dt.datetime, bars: Bars) -> dict[str, Any] | None:
    """The checked alert, or None for a test."""
    blocks = re.findall(r"```(?:json)?\s*\n(.*?)```", body, re.S)
    if len(blocks) != 1:
        raise Rejected("not exactly one data block")
    try:
        a = json.loads(blocks[0])
    except ValueError:
        raise Rejected("data block is not valid JSON") from None
    if not isinstance(a, dict) or a.get("schema") != SCHEMA:
        raise Rejected("unknown schema")
    if a.get("test") is not False:
        if a.get("test") is True:
            return None
        raise Rejected("bad test mark")
    name = a.get("alert_id")
    if not isinstance(name, str) or not re.fullmatch(r"\d{4}-\d\d-\d\dT\d\d:\d\dZ", name, re.ASCII):
        raise Rejected("bad alert_id")
    alert, start = parse_time(name[:-1] + ":00Z"), parse_time(a.get("move_start_utc"))
    # The owner approves each comment by hand, so it can come later than the alert.
    if not posted - LOOKBACK <= alert <= posted + dt.timedelta(minutes=2):
        raise Rejected("alert_id does not match the time of posting")
    if not alert - dt.timedelta(hours=2) <= start <= alert:
        raise Rejected("the start does not match the alert")
    before, price = (_number(a.get(k), 1, 1e8, k) for k in ("price_1h_ago", "price_now"))
    move = _number(a.get("move_pct"), -90, 900, "move_pct")
    if abs(move) < MIN_MOVE or abs((price / before - 1) * 100 - move) > 0.1:
        raise Rejected("move_pct does not match the prices")
    if not bars or bars[-1][0] + INTERVAL_MS < alert.timestamp() * 1000:
        raise TooNew
    if not fits(price, alert, bars) or not fits(before, alert - dt.timedelta(hours=1), bars):
        raise Rejected("the prices do not fit our own prices")
    out = {"alert_utc": iso(alert), "stage": _one_of(a.get("stage"), ("first", "update"), "stage"), "posted_at": iso(posted),
           "move_start_utc": iso(start), "price_before": before, "price_alert": price, "move_pct": round((price / before - 1) * 100, 2)}
    return {**out, **reason_part(a, start, posted)}


def reason_part(a: dict[str, Any], start: dt.datetime, posted: dt.datetime) -> dict[str, Any]:
    kind, listed = _one_of(a.get("news_type"), TYPES, "news_type"), a.get("sources")
    words, duration = _one_of(a.get("words_or_decision"), WORDS, "words_or_decision"), _one_of(a.get("duration"), DURATIONS, "duration")
    text = _text(a.get("reason"), 300, "reason")
    event = None if a.get("event_utc") is None else parse_time(a["event_utc"])
    if not isinstance(listed, list) or len(listed) > 2 or not all(isinstance(s, dict) for s in listed):
        raise Rejected("bad sources")
    sources = []
    for s in listed:
        url, seen = s.get("url"), parse_time(s.get("published_utc"))
        if not isinstance(url, str) or not re.fullmatch(r"https://[^\s<>\"'\\@]{4,400}", url) or seen > posted:
            raise Rejected("bad source")
        sources.append({"name": _text(s.get("name"), 60, "source name"), "url": url, "published_utc": iso(seen)})
    known = kind != "none" and text.lower().rstrip(".") != "no clear reason"
    in_time = event <= start if event else any(parse_time(s["published_utc"]) <= start for s in sources)
    if not known or not sources or not in_time:
        return {"reason": None, "refused": known}
    return {"reason": text, "refused": False, "news_type": kind, "words_or_decision": words, "duration": duration,
            "event_utc": iso(event) if event else None, "sources": sources}


def read_comments(now: dt.datetime, env: Any = os.environ, http: Callable[..., Any] = _http) -> list[tuple[str, dt.datetime, str]]:
    token = env.get("GITHUB_TOKEN", "")
    rows = http(f"{GITHUB_URL}?per_page=100&since={iso(now - LOOKBACK)}", {"Authorization": "Bearer " + token} if token else {})
    return [(str(c["id"]), parse_time(c["created_at"]), c["body"] or "") for c in rows
            if (c.get("performed_via_github_app") or {}).get("slug") == APP and (c.get("user") or {}).get("login") == OWNER
            and c["created_at"] == c["updated_at"]]


def newest(rows: list[dict[str, Any]], now: dt.datetime) -> dict[str, Any] | None:
    """The newest alert of the last 24 hours. The move is that of its first comment, the reason that of its last one."""
    rows = [r for r in rows if dt.timedelta(0) <= now - parse_time(r["alert_utc"]) <= SHOW]
    if not rows:
        return None
    alert = max(r["alert_utc"] for r in rows)
    parts = {r["stage"]: r for r in rows if r["alert_utc"] == alert}
    first, last = parts.get("first") or parts["update"], parts.get("update") or parts["first"]
    keep = ("stage", "move_start_utc", "reason", "news_type", "words_or_decision", "duration", "event_utc", "sources")
    return {**{k: first[k] for k in ("alert_utc", "price_before", "price_alert", "move_pct")}, **{k: last[k] for k in keep if k in last}}


def run(root: Path, now: dt.datetime, read: Callable[..., Any] = read_comments) -> dict[str, Any] | None:
    folder, bars = root / "context/moves", read_bars(root)
    rows = [json.loads(x) for f in sorted(folder.glob("*.jsonl")) for x in f.read_text().splitlines() if x.strip()]
    try:
        for ref, posted, body in sorted(read(now), key=lambda c: (c[1], c[0])):
            if "cpx-muse-alert" not in body or posted > now + dt.timedelta(minutes=5):
                continue
            try:
                alert = parse(body, posted, bars)
            except TooNew:
                print("move alert: waits for our own prices")
                continue
            except Rejected as e:  # the message never contains text of the comment
                print(f"move alert: not accepted ({e})")
                continue
            if alert is None or any((r["alert_utc"], r["stage"]) == (alert["alert_utc"], alert["stage"]) for r in rows):
                continue
            row = {"schema": SCHEMA, "source": "muse", "ref": ref, "seen_at": iso(now), **alert}
            folder.mkdir(parents=True, exist_ok=True)
            with (folder / f"{now:%Y-%m}.jsonl").open("a", encoding="utf-8") as f:
                f.write(json.dumps(row, ensure_ascii=False, sort_keys=True) + "\n")
            rows.append(row)
    except Exception as e:  # a failed read keeps the alerts that are already stored
        print(f"move alert: page not read ({e if isinstance(e, RuntimeError) else type(e).__name__})")
    alert = newest(rows, now)
    path = root / "summary.json"
    path.write_text(json.dumps({**json.loads(path.read_text()), "move": alert}, ensure_ascii=False, indent=2, allow_nan=False) + "\n")
    print(f"move alert: {len(rows)} stored, card {'on' if alert else 'off'}")
    return alert


if __name__ == "__main__":
    if len(sys.argv) != 3 or sys.argv[1] != "run":
        sys.exit("usage: python -m models.move_alerts run <ledger>")
    run(Path(sys.argv[2]), dt.datetime.now(UTC).replace(microsecond=0))
