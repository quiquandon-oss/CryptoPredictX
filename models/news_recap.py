"""Daily news recaps written by ChatGPT (GitHub issue 76), Grok (Linear QUI-83) and Gemini (Linear QUI-87).

Owner decisions 37 and 40, 24 Dec 2026. Each hourly run reads all places, checks the data block of a new recap,
appends it once to the public ledger (`context/news/<YYYY-MM>.jsonl`) and puts the latest recap of each source with
an ok/stale status into `summary.json` for the News page. A writer can post again on the same day: every recap stays
stored and the newest one is shown (owner decision 160, 25 Dec 2026). Collection only: no model reads a recap.
Gemini is the third writer since owner decisions 207 and 214, 26 Dec 2026.
A section or coin may have a short `title` and `simple` text in easy words; an unusable one is left out.

    python -m models.news_recap run <ledger>
"""
from __future__ import annotations

import datetime as dt
import json
import math
import os
import re
import sys
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any, Callable
from zoneinfo import ZoneInfo

SCHEMA = "cpx-news-recap/2"
SECTIONS = ("crypto", "macro", "micro", "geopolitics")
COINS = ("ETH", "SOL", "LINK", "HYPE")
SOURCES = ("chatgpt", "grok", "gemini")
GITHUB_URL = "https://api.github.com/repos/quiquandon-oss/CryptoPredictX/issues/76/comments"
CHATGPT_APP = "chatgpt-codex-connector"
# Owner decision, 24 Dec 2026: a valid recap on the Grok page (Linear QUI-83) is Grok's recap.
# The writing app is stored with it when Linear gives it.
LINEAR_URL = "https://api.linear.app/graphql"
GROK_PAGE, GEMINI_PAGE = "QUI-83", "QUI-87"
# The Gemini page also holds test posts and talk about the work. Only a comment that starts with this line is a recap.
GEMINI_TITLE = "# Gemini news recap"
LINEAR_QUERY = """query($page: String!, $since: DateTimeOrDuration!) { issue(id: $page) {
  comments(first: 50, filter: {createdAt: {gte: $since}}) { nodes { id body createdAt editedAt botActor { type id } } } } }"""
FRESH = dt.timedelta(hours=26)
LOOKBACK = dt.timedelta(days=3)
UTC = dt.timezone.utc
EASY = {"title": 80, "simple": 200}  # optional texts and their longest length


class Rejected(ValueError):
    """A comment that is not a valid recap. The message never contains text of the comment."""


def parse_time(v: Any) -> dt.datetime:
    if not isinstance(v, str) or not re.fullmatch(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(\.\d+)?Z", v, re.ASCII):
        raise Rejected("bad time")
    try:
        return dt.datetime.fromisoformat(v.replace("Z", "+00:00"))
    except ValueError:
        raise Rejected("bad time") from None


def iso(t: dt.datetime) -> str:
    return t.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def _number(v: Any, low: float, high: float, name: str) -> float:
    if isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v) or not low <= v <= high:
        raise Rejected(f"bad {name}")
    return v


def _part(v: Any, weight: str) -> dict[str, Any]:
    if not isinstance(v, dict):
        raise Rejected("bad section")
    links = v.get("links", [])
    if not isinstance(links, list) or not all(isinstance(x, str) for x in links):
        raise Rejected("bad links")
    return {"score": _number(v.get("score"), -2, 2, "score"), weight: _number(v.get(weight), 0, 100, weight),
            "confidence": _number(v.get("confidence"), 0, 1, "confidence"),
            "links": [x for x in links if re.fullmatch(r"https://[^\s<>\"'\\]{4,400}", x)][:6], **_easy(v)}


def _easy(v: dict[str, Any]) -> dict[str, str]:
    """The usable optional texts. A bad one is left out: it is never cut and never rejects the recap."""
    texts = {k: plain(v[k]) for k in EASY if isinstance(v.get(k), str)}
    return {k: t for k, t in texts.items() if 0 < len(t) <= EASY[k] and t.isprintable() and not re.search(r"https?://|www\.", t, re.I)}


def plain(text: str) -> str:
    """Markdown to plain text. A link keeps its words; a link whose words are the address is dropped."""
    text = re.sub(r"\[([^\]]*)\]\(<?[^)>\s]*>?\)", lambda m: "" if m[1].startswith("http") else m[1], text)
    text = re.sub(r"\\([\\`*_~\[\]()#+.!-])", r"\1", text)
    text = re.sub(r"[*`]+|[\x00-\x1f\x7f]", "", text)
    return re.sub(r"\s+([.,;)])", r"\1", re.sub(r"\s+", " ", text)).strip()


def facts(body: str) -> dict[str, list[str]]:
    """The bullet points under each section and coin heading, as plain text."""
    out: dict[str, list[str]] = {}
    current = None
    for line in body.splitlines():
        line = line.strip()
        bullet = re.match(r"[-*•]\s+(.*)", line)
        if bullet:
            if current and len(out.setdefault(current, [])) < 3:
                text = plain(bullet[1])
                if text:
                    out[current].append(text if len(text) <= 500 else text[:499].rstrip() + "…")
        elif line.startswith(("#", "**")):
            word = re.match(r"[#*\s\d.]*([A-Za-z]+)", line)
            name = word[1] if word else ""
            current = name.lower() if name.lower() in SECTIONS else name if name in COINS else None
    return out


def parse(body: str, posted: dt.datetime) -> dict[str, Any]:
    blocks = re.findall(r"```(?:json)?\s*\n(.*?)```", body, re.S)
    if len(blocks) != 1:
        raise Rejected("not exactly one data block")
    try:
        data = json.loads(blocks[0])
    except ValueError:
        raise Rejected("data block is not valid JSON") from None
    if not isinstance(data, dict) or data.get("schema") != SCHEMA:
        raise Rejected("unknown schema")
    if data.get("date") not in {posted.astimezone(z).date().isoformat() for z in (UTC, ZoneInfo("Europe/Madrid"))}:
        raise Rejected("date is not the day of posting")
    cutoff = parse_time(data.get("cutoff_utc"))
    if not posted - dt.timedelta(hours=6) <= cutoff <= posted + dt.timedelta(minutes=10):
        raise Rejected("cutoff does not match the time of posting")
    out: dict[str, Any] = {"date": data["date"], "posted_at": iso(posted), "cutoff_utc": iso(cutoff)}
    if data.get("status") == "failed":
        return {**out, "status": "failed"}
    if data.get("status") != "ok":
        raise Rejected("bad status")
    sections, coins = data.get("sections"), data.get("coins")
    if not isinstance(sections, dict) or set(sections) != set(SECTIONS) or not isinstance(coins, dict) or set(coins) != set(COINS):
        raise Rejected("sections or coins are missing")
    text = facts(body[: body.index("```")])
    out["status"] = "ok"
    out["sections"] = {k: {**_part(sections[k], "weight"), "facts": text.get(k, [])} for k in SECTIONS}
    out["coins"] = {k: {**_part(coins[k], "own_weight"), "facts": text.get(k, [])} for k in COINS}
    if abs(sum(s["weight"] for s in out["sections"].values()) - 100) > 0.5:
        raise Rejected("section weights do not add up to 100")
    events = data.get("events_next_24h", [])
    if not isinstance(events, list) or not all(isinstance(e, dict) and isinstance(e.get("name"), str) for e in events):
        raise Rejected("bad events")
    out["events"] = [{"time_utc": iso(parse_time(e.get("time_utc"))), "name": plain(e["name"])[:200],
                      "importance": int(_number(e.get("importance"), 1, 3, "importance"))} for e in events[:8]]
    # The ledger is public: a recap with an e-mail address is never stored.
    if re.search(r"[\w.+-]+@[\w-]+\.\w", json.dumps(out, ensure_ascii=False)):
        raise Rejected("contains an e-mail address")
    btc = sum(s["score"] * s["weight"] for s in out["sections"].values()) / 100
    out["totals"] = {"BTC": round(btc, 3), **{k: round((btc * (100 - c["own_weight"]) + c["score"] * c["own_weight"]) / 100, 3)
                                              for k, c in out["coins"].items()}}
    return out


def _http(url: str, headers: dict[str, str], payload: Any = None, opener: Callable[..., Any] = urllib.request.urlopen) -> Any:
    req = urllib.request.Request(url, data=None if payload is None else json.dumps(payload).encode(),
                                 headers={"User-Agent": "cryptopredictx", "Content-Type": "application/json", **headers})
    try:
        with opener(req, timeout=20) as r:
            return json.loads(r.read(4_000_000))
    except urllib.error.HTTPError as e:
        raise RuntimeError(f"HTTP {e.code}") from None
    except (OSError, ValueError) as e:
        raise RuntimeError(type(e).__name__) from None


def read_chatgpt(now: dt.datetime, env: Any = os.environ, http: Callable[..., Any] = _http) -> list[tuple[str, dt.datetime, str, str | None]]:
    token = env.get("GITHUB_TOKEN", "")
    rows = http(f"{GITHUB_URL}?per_page=100&since={iso(now - LOOKBACK)}", {"Authorization": "Bearer " + token} if token else {})
    # Oldest first. GitHub gives whole seconds, and its comment numbers grow with time.
    return [(str(c["id"]), parse_time(c["created_at"]), c["body"] or "", CHATGPT_APP) for c in sorted(rows, key=lambda c: int(c["id"]))
            if (c.get("performed_via_github_app") or {}).get("slug") == CHATGPT_APP and c["created_at"] == c["updated_at"]]


def _read_linear(page: str, now: dt.datetime, env: Any, http: Callable[..., Any]) -> list[tuple[str, dt.datetime, str, str | None]]:
    key = env.get("CPX_LINEAR_READ_KEY", "").strip()
    if not key:
        raise RuntimeError("Linear key is not set")
    r = http(LINEAR_URL, {"Authorization": key}, {"query": LINEAR_QUERY, "variables": {"page": page, "since": iso(now - LOOKBACK)}})
    issue = (r.get("data") or {}).get("issue") if isinstance(r, dict) and not r.get("errors") else None
    if not issue:
        raise RuntimeError("Linear did not return the page")
    # Oldest first. The ids of Linear say nothing about time, so its own order is kept for comments of the same
    # millisecond. Linear orders by time but does not document the direction: the first and the last comment show it.
    nodes = issue["comments"]["nodes"]
    if nodes and parse_time(nodes[0]["createdAt"]) >= parse_time(nodes[-1]["createdAt"]):
        nodes = nodes[::-1]
    return [(c["id"], parse_time(c["createdAt"]), c["body"] or "", _app(c.get("botActor"))) for c in nodes if not c["editedAt"]]


def read_grok(now: dt.datetime, env: Any = os.environ, http: Callable[..., Any] = _http) -> list[tuple[str, dt.datetime, str, str | None]]:
    return _read_linear(GROK_PAGE, now, env, http)


def read_gemini(now: dt.datetime, env: Any = os.environ, http: Callable[..., Any] = _http) -> list[tuple[str, dt.datetime, str, str | None]]:
    return [c for c in _read_linear(GEMINI_PAGE, now, env, http) if (c[2].splitlines() or [""])[0].rstrip() == GEMINI_TITLE]


def _app(bot: Any) -> str | None:
    """The app that wrote a Linear comment, if Linear gives it. Never the name of a person."""
    parts = [bot.get("type"), bot.get("id")] if isinstance(bot, dict) else []
    return ":".join(parts) if len(parts) == 2 and all(isinstance(x, str) and re.fullmatch(r"[\w-]{1,80}", x, re.ASCII) for x in parts) else None


# (id, time of posting, text, writing app or None)
READERS = {"chatgpt": read_chatgpt, "grok": read_grok, "gemini": read_gemini}


def stored(ledger: Path) -> list[dict[str, Any]]:
    return [json.loads(x) for f in sorted((ledger / "context/news").glob("*.jsonl")) for x in f.read_text().splitlines() if x.strip()]


def run(ledger: Path, now: dt.datetime, readers: dict[str, Callable[..., Any]] = READERS) -> dict[str, Any]:
    rows, status = stored(ledger), []
    for source in SOURCES:
        failed, rejected = "", ""           # the read of this run failed / the newest recap is not valid
        try:
            for ref, posted, body, app in sorted(readers[source](now), key=lambda c: c[1]):  # stable: on a tie the reader's order counts
                if posted > now + dt.timedelta(minutes=5) or "cpx-news-recap" not in body:
                    continue
                try:
                    recap = parse(body, posted)
                except Rejected as e:
                    # A second, broken comment on a day that already has a valid recap changes nothing.
                    if not any(r["source"] == source and r["date"] == iso(posted)[:10] for r in rows):
                        rejected = f"Recap not accepted: {e}"
                    continue
                rejected = ""
                # A new recap on the same day is added and the newest one is shown (owner decision 160). A later note
                # that the writer could not read the news does not hide a good recap of that day.
                if any(r["source"] == source and (r["ref"] == ref or recap["status"] != "ok" and r["date"] == recap["date"]) for r in rows):
                    continue
                row = {"schema": SCHEMA, "source": source, "ref": ref, "seen_at": iso(now), "app": app, **recap}
                path = ledger / "context/news" / f"{now:%Y-%m}.jsonl"
                path.parent.mkdir(parents=True, exist_ok=True)
                with path.open("a", encoding="utf-8") as f:
                    f.write(json.dumps(row, ensure_ascii=False, sort_keys=True) + "\n")
                rows.append(row)
        except Exception as e:  # one source never stops the others
            failed = str(e) if isinstance(e, RuntimeError) else type(e).__name__
        # `posted_at` has whole seconds. Recaps are stored in the order of posting, so on a tie the last stored one is newer.
        last = max(((r["posted_at"], i, r) for i, r in enumerate(rows) if r["source"] == source), default=(None,))[-1]
        reason = failed or rejected
        if not reason and (last is None or now - parse_time(last["posted_at"]) > FRESH):
            reason = "No recap in the last 26 hours"
        if not reason and last["status"] != "ok":
            reason = "The writer could not read the news"
        status.append({"source": source, "status": "stale" if reason else "ok", "reason": reason, "recap": last})
        print(f"news {source}: {status[-1]['status']} {reason}".rstrip(), f"app={last['app']}" if last else "")
    news = {"checked_at": iso(now), "rows": status}
    path = ledger / "summary.json"
    if path.exists():
        summary = json.loads(path.read_text())
        path.write_text(json.dumps({**summary, "news": news}, ensure_ascii=False, indent=2) + "\n")
    return news


if __name__ == "__main__":
    if len(sys.argv) != 3 or sys.argv[1] != "run":
        sys.exit("usage: python -m models.news_recap run <ledger>")
    run(Path(sys.argv[2]), dt.datetime.now(UTC).replace(microsecond=0))
