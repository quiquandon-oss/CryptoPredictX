"""Two cards of the News page written by the Muse AI (GitHub issue 98; owner decision 151, 25 Dec 2026).

  events   the events of the next 7 days that can move Bitcoin
  voices   important statements and decisions of the last 24 hours

A comment holds one full list, or both. A new list replaces the old one. Each hourly run checks new comments, appends a
good one once to the public ledger (`context/muse/<YYYY-MM>.jsonl`) and puts the newest lists into `summary.json` as `muse`.
`muse.last` says what happened to the newest comment, so Muse can read the public file, see its cards and repair a mistake.
Collection and two cards only: no model reads them, and they change no forecast.

    python -m models.muse_cards run <ledger>
"""
from __future__ import annotations

import datetime as dt
import json
import re
import sys
from pathlib import Path
from typing import Any, Callable

from models.move_alerts import WORDS, _one_of, _text, read_comments
from models.news_recap import UTC, Rejected, iso, parse_time

SCHEMA = "cpx-muse-cards/1"
TOPICS = ("trade", "interest_rates", "crypto_rules", "war_and_peace", "government_money", "bitcoin", "other")
# The date of an event must come from the place that makes it.
OFFICIAL = ("federalreserve.gov", "bls.gov", "bea.gov", "census.gov", "dol.gov", "treasury.gov", "eia.gov", "whitehouse.gov", "congress.gov",
            "supremecourt.gov", "sec.gov", "cftc.gov", "ecb.europa.eu", "ec.europa.eu", "consilium.europa.eu", "bankofengland.co.uk", "boj.or.jp",
            "stats.gov.cn", "opec.org", "nyse.com", "nasdaq.com", "cmegroup.com", "deribit.com", "ismworld.org")
# A statement must come from an official site or from a well-known newsroom. No social network: there, anybody can write.
NEWS = ("state.gov", "ustr.gov", "justice.gov", "gov.uk", "gov.cn", "nato.int", "un.org", "imf.org", "bis.org",
        "reuters.com", "apnews.com", "bloomberg.com", "ft.com", "wsj.com", "nytimes.com", "washingtonpost.com", "cnbc.com", "cnn.com", "bbc.com", "bbc.co.uk",
        "theguardian.com", "axios.com", "politico.com", "politico.eu", "aljazeera.com", "dw.com", "france24.com", "elpais.com", "lemonde.fr", "nikkei.com",
        "coindesk.com", "theblock.co", "cointelegraph.com", "decrypt.co")
# "Next 7 days" is 7 times 24 hours after the list was posted. A whole day counts from 00:00 UTC. The page uses the same limit.
AHEAD, SHOW = dt.timedelta(days=7), dt.timedelta(hours=24)
MOST = {"events": 10, "voices": 5}


def _url(v: Any, sites: tuple[str, ...], name: str) -> str:
    if not isinstance(v, str) or not re.fullmatch(r"https://[^\s<>\"'\\@]{4,400}", v):
        raise Rejected("bad source")
    host = re.match(r"https://([^/:?#]*)", v)[1].lower()
    if not any(host == x or host.endswith("." + x) for x in sites):
        raise Rejected(f"not {name} source")
    return v


def _event(e: dict[str, Any], posted: dt.datetime) -> dict[str, Any]:
    at, day, level, url = parse_time(e.get("time_utc")), e.get("all_day", False), e.get("importance"), _url(e.get("url"), OFFICIAL, "an official")
    if not isinstance(day, bool) or (day and (at.hour, at.minute, at.second) != (0, 0, 0)):
        raise Rejected("bad all_day")
    if not posted - (dt.timedelta(days=1) if day else dt.timedelta(0)) <= at <= posted + AHEAD:
        raise Rejected("not in the next 7 days")
    if isinstance(level, bool) or level not in (1, 2, 3):
        raise Rejected("bad importance")
    return {"time_utc": iso(at), "all_day": day, "importance": level, "name": _text(e.get("name"), 60, "name"), "why": _text(e.get("why"), 120, "why"), "url": url}


def _voice(v: dict[str, Any], posted: dt.datetime) -> dict[str, Any]:
    said, seen = parse_time(v.get("said_utc")), parse_time(v.get("published_utc"))
    if not posted - SHOW <= said <= posted:
        raise Rejected("not in the last 24 hours")
    if not said <= seen <= posted:
        raise Rejected("the source is not from after the statement")
    return {"said_utc": iso(said), "who": _text(v.get("who"), 40, "who"), "text": _text(v.get("text"), 160, "text"),
            "words_or_decision": _one_of(v.get("words_or_decision"), WORDS, "words_or_decision"), "topic": _one_of(v.get("topic"), TOPICS, "topic"),
            "source": _text(v.get("source"), 40, "source name"), "url": _url(v.get("url"), OFFICIAL + NEWS, "an official or well-known"), "published_utc": iso(seen)}


CHECK: dict[str, Callable[[dict[str, Any], dt.datetime], dict[str, Any]]] = {"events": _event, "voices": _voice}


def parse(body: str, posted: dt.datetime) -> tuple[dict[str, list[dict[str, Any]]] | None, list[str]]:
    """(the lists or None for a test, the entries that were left out and why). One bad entry does not stop the others."""
    blocks = re.findall(r"```(?:json)?\s*\n(.*?)```", body, re.S)
    if len(blocks) != 1:
        raise Rejected("not exactly one data block")
    try:
        data = json.loads(blocks[0])
    except (ValueError, RecursionError):
        raise Rejected("data block is not valid JSON") from None
    if not isinstance(data, dict) or data.get("schema") != SCHEMA:
        raise Rejected("unknown schema")
    if not isinstance(data.get("test"), bool):
        raise Rejected("bad test mark")
    found = [k for k in CHECK if k in data]
    if not found:
        raise Rejected("no list")
    lists: dict[str, list[dict[str, Any]]] = {}
    left_out = []
    for kind in found:
        rows = data[kind]
        if not isinstance(rows, list) or len(rows) > MOST[kind]:
            raise Rejected(f"bad {kind}")
        good = []
        for i, row in enumerate(rows, 1):
            try:
                if not isinstance(row, dict):
                    raise Rejected("bad entry")
                good.append(CHECK[kind](row, posted))
            except Rejected as e:
                left_out.append(f"{kind} {i}: {e}")
        if rows and not good:
            continue                         # nothing usable: the old list stays
        lists[kind] = sorted(good, key=lambda r: r.get("time_utc") or r["said_utc"], reverse=kind == "voices")
    return (None if data["test"] else lists), left_out


def cards(rows: list[dict[str, Any]], now: dt.datetime) -> dict[str, Any]:
    """The newest list of each kind, without the entries that are over."""
    out: dict[str, Any] = {}
    for kind in CHECK:
        newest = max((r for r in rows if kind in r), key=lambda r: (r["posted_at"], r["ref"]), default=None)
        if newest is None:
            continue
        if kind == "events":
            keep = [e for e in newest[kind] if parse_time(e["time_utc"]) + (SHOW if e["all_day"] else dt.timedelta(0)) > now]
        else:
            keep = [v for v in newest[kind] if now - parse_time(v["said_utc"]) <= SHOW]
        out[kind] = {"posted_at": newest["posted_at"], "rows": keep}
    return out


def run(root: Path, now: dt.datetime, read: Callable[..., Any] = read_comments) -> dict[str, Any]:
    folder = root / "context/muse"
    rows = [json.loads(x) for f in sorted(folder.glob("*.jsonl")) for x in f.read_text().splitlines() if x.strip()]
    last = None
    try:
        for ref, posted, body in sorted(read(now), key=lambda c: (c[1], c[0])):
            if "cpx-muse-cards" not in body or posted > now + dt.timedelta(minutes=5):
                continue
            last = {"ref": ref, "posted_at": iso(posted), "accepted": False, "test": False, "problems": []}
            try:
                lists, last["problems"] = parse(body, posted)
            except Rejected as e:                       # the message never contains text of the comment
                last["problems"] = [str(e)]
                continue
            last["test"], last["accepted"] = lists is None, lists is None or bool(lists)
            if not lists or any(r["ref"] == ref for r in rows):
                continue
            row = {"schema": SCHEMA, "source": "muse", "ref": ref, "posted_at": iso(posted), "seen_at": iso(now), **lists}
            folder.mkdir(parents=True, exist_ok=True)
            with (folder / f"{now:%Y-%m}.jsonl").open("a", encoding="utf-8") as f:
                f.write(json.dumps(row, ensure_ascii=False, sort_keys=True) + "\n")
            rows.append(row)
    except Exception as e:  # a failed read keeps the lists that are already stored
        print(f"muse cards: page not read ({e if isinstance(e, RuntimeError) else type(e).__name__})")
    out = {**cards(rows, now), "last": last}
    path = root / "summary.json"
    path.write_text(json.dumps({**json.loads(path.read_text()), "muse": out}, ensure_ascii=False, indent=2, allow_nan=False) + "\n")
    print(f"muse cards: {len(rows)} stored, last comment {'none' if last is None else 'accepted' if last['accepted'] else 'not accepted'}")
    return out


if __name__ == "__main__":
    if len(sys.argv) != 3 or sys.argv[1] != "run":
        sys.exit("usage: python -m models.muse_cards run <ledger>")
    run(Path(sys.argv[2]), dt.datetime.now(UTC).replace(microsecond=0))
