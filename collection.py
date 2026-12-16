"""Read the collector's raw files (data/raw/<date>/*.json) into one row per API call.

Shared by the monitor dashboard and, later, the DuckDB loader. Standard library only.

"New" means: an article id this company has never returned before, in any earlier
call. The same article can be new for two companies (e.g. a Nvidia + Alphabet headline).
"""

import json
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent
RAW_DIR = ROOT / "data" / "raw"

PAYWALLED = "ONLY AVAILABLE IN"  # free-plan placeholder text, treat as missing
SENTIMENT_LABELS = {"positive", "neutral", "negative"}


def _parse_time(value):
    if not value:
        return None
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None


def _has_text(value):
    return isinstance(value, str) and value.strip() != "" and PAYWALLED not in value


def _valid_sentiment(article):
    sent = (article.get("ai") or {}).get("sentiment")
    if not isinstance(sent, dict) or sent.get("label") not in SENTIMENT_LABELS:
        return False
    score = sent.get("score") or {}
    try:
        total = sum(float(score[k]) for k in ("positive", "neutral", "negative"))
    except (KeyError, TypeError, ValueError):
        return False
    return 95 <= total <= 105  # percentages; allow rounding


def _error_message(record):
    resp = record.get("response")
    if not isinstance(resp, dict):
        return "unreadable response"
    if resp.get("network_error"):
        return f"network: {resp['network_error']}"
    if resp.get("status") == "success":
        return None
    results = resp.get("results")
    if isinstance(results, dict) and results.get("message"):
        return f"{results.get('code', 'error')}: {results['message']}"
    return resp.get("message") or f"status={resp.get('status')}"


def load_calls(raw_dir=None):
    """Return one dict per saved API call, oldest first."""
    records = []
    for path in sorted(Path(raw_dir or RAW_DIR).rglob("*.json")):
        try:
            record = json.loads(path.read_text())
        except (OSError, json.JSONDecodeError):
            records.append({"path": path, "record": None})
            continue
        records.append({"path": path, "record": record})
    records.sort(key=lambda r: r["path"].name)  # names start with the UTC timestamp

    seen_by_slot = {}
    seen_by_slot_endpoint = {}  # (slot, "news"/"market") -> ids, for per-endpoint unique counts
    seen_anywhere = set()  # across all companies, for the overall unique total
    calls = []
    for item in records:
        path, record = item["path"], item["record"]
        if record is None:
            try:  # time from the file name, e.g. 20261215T003343Z_NVDA.json
                stamp = datetime.strptime(path.name[:16], "%Y%m%dT%H%M%SZ").replace(tzinfo=timezone.utc)
            except ValueError:
                stamp = None
            calls.append({"file": path.name, "fetched_at": stamp, "slot": path.stem.split("_", 1)[-1],
                          "tick_id": None, "tick_call": None,
                          "http_status": None, "ok": False, "error": "file is not valid JSON",
                          "endpoint": None, "returned": 0, "new": 0, "new_endpoint": 0, "new_original": 0, "new_overall": 0, "repeats": 0, "dup_flagged": 0,
                          "with_title": 0, "with_snippet": 0, "valid_sentiment": 0,
                          "span_min": None, "lag_h": None, "query": None})
            continue

        slot = record.get("slot")
        resp = record.get("response") if isinstance(record.get("response"), dict) else {}
        error = _error_message(record)
        articles = resp.get("results") if isinstance(resp.get("results"), list) else []

        seen = seen_by_slot.setdefault(slot, set())
        ids = [a.get("id") or a.get("article_id") for a in articles]
        new_ids = {i for i in ids if i and i not in seen}
        seen.update(i for i in ids if i)
        syndicated = {(a.get("id") or a.get("article_id")) for a in articles if a.get("duplicate")}
        new_anywhere = {i for i in ids if i and i not in seen_anywhere}
        seen_anywhere.update(i for i in ids if i)
        endpoint = (record.get("endpoint") or "").rstrip("/").rsplit("/", 1)[-1] or None  # "news" or "market"
        seen_ep = seen_by_slot_endpoint.setdefault((slot, endpoint), set())
        new_endpoint = {i for i in ids if i and i not in seen_ep}
        seen_ep.update(i for i in ids if i)

        fetched_at = _parse_time(record.get("fetched_at"))
        published = sorted(t for t in (_parse_time(a.get("published_at") or a.get("pubDate")) for a in articles) if t)
        params = record.get("params") or {}
        calls.append({
            "file": path.name,
            "fetched_at": fetched_at,
            "tick_id": record.get("tick_id"),  # absent in files saved before 2026-12-15 02:00 UTC
            "tick_call": record.get("tick_call"),
            "slot": slot,
            "query": params.get("q_in_title") or params.get("market_id") or record.get("query"),
            "http_status": record.get("http_status"),
            "ok": error is None and record.get("http_status") == 200,
            "error": error,
            "endpoint": endpoint,
            "returned": len(articles),
            "new": len(new_ids),  # summed per company = that company's unique articles
            "new_endpoint": len(new_endpoint),  # summed per company and endpoint = unique from that endpoint
            "new_original": len(new_ids - syndicated),  # same, without syndicated copies
            "new_overall": len(new_anywhere),  # summed over all calls = unique articles overall
            "repeats": len(articles) - len(new_ids),
            "dup_flagged": sum(1 for a in articles if a.get("duplicate")),
            "with_title": sum(1 for a in articles if _has_text(a.get("title"))),
            "with_snippet": sum(1 for a in articles if _has_text(a.get("meta_description") or a.get("description"))),
            "valid_sentiment": sum(1 for a in articles if _valid_sentiment(a)),
            "span_min": round((published[-1] - published[0]).total_seconds() / 60) if len(published) > 1 else None,
            "lag_h": round((fetched_at - published[-1]).total_seconds() / 3600, 1) if published and fetched_at else None,
        })
    return calls


def _stamp_from_name(name):
    try:  # e.g. 20261215T003343Z_NVDA.json
        return datetime.strptime(name[:16], "%Y%m%dT%H%M%SZ").replace(tzinfo=timezone.utc)
    except ValueError:
        return None


def load_records(raw_dir=None):
    """Return one dict per raw file, ordered by (fetched_at, file name). Read-only.

    {"call_file", "fetched_at", "slot", "record", "error", "articles"}: `record` is None
    for a file that isn't valid JSON; `articles` is response.results when it's a list.
    """
    out = []
    for path in Path(raw_dir or RAW_DIR).rglob("*.json"):
        try:
            record = json.loads(path.read_text())
        except (OSError, json.JSONDecodeError):
            record = None
        if not isinstance(record, dict):
            out.append({"call_file": path.name, "fetched_at": _stamp_from_name(path.name),
                        "slot": path.stem.split("_", 1)[-1], "record": None,
                        "error": "file is not valid JSON", "articles": []})
            continue
        resp = record.get("response") if isinstance(record.get("response"), dict) else {}
        results = resp.get("results")
        out.append({
            "call_file": path.name,
            "fetched_at": _parse_time(record.get("fetched_at")) or _stamp_from_name(path.name),
            "slot": record.get("slot"),
            "record": record,
            "error": _error_message(record),
            "articles": ([a for a in results if isinstance(a, dict)]
                         if isinstance(results, list) and _error_message(record) is None else []),
        })
    far_past = datetime.min.replace(tzinfo=timezone.utc)
    out.sort(key=lambda r: (r["fetched_at"] or far_past, r["call_file"]))
    return out


def call_status(call):
    """green: ok and 10 articles; yellow: ok but fewer than 10; red: failed."""
    if not call["ok"]:
        return "red"
    return "green" if call["returned"] >= 10 else "yellow"


def group_batches(calls, calls_per_tick=2, gap_after_minutes=20):
    """Group calls into the 15-minute ticks that made them, newest first.

    A batch is red if any call failed, yellow if every call worked but one returned fewer
    than 10 articles or the tick made fewer calls than expected (e.g. the credit guard
    skipped one), else green. Gaps longer than `gap_after_minutes` between ticks are
    returned as {"gap": True, ...} entries: the loop was not running.
    """
    def tick_of(call):  # missing ids can arrive as None or NaN (after a pandas round trip)
        tick = call.get("tick_id")
        return tick if isinstance(tick, str) and tick else None

    ordered = sorted((c for c in calls if c["fetched_at"] is not None), key=lambda c: c["fetched_at"])
    batches = []
    for call in ordered:
        current = batches[-1] if batches else None
        tick = tick_of(call)
        same_tick = current is not None and (
            (tick is not None and tick == current["tick_id"])
            or (tick is None and current["tick_id"] is None  # older files: same tick if within 2 min
                and (call["fetched_at"] - current["started_at"]).total_seconds() < 120))
        if same_tick:
            current["calls"].append(call)
        else:
            batches.append({"tick_id": tick, "started_at": call["fetched_at"], "calls": [call]})

    for b in batches:
        statuses = [call_status(c) for c in b["calls"]]
        if "red" in statuses:
            b["status"] = "red"
        elif "yellow" in statuses or len(b["calls"]) < calls_per_tick:
            b["status"] = "yellow"
        else:
            b["status"] = "green"

    out = []
    for prev, b in zip([None] + batches, batches):
        if prev is not None:
            minutes = (b["started_at"] - prev["started_at"]).total_seconds() / 60
            if minutes > gap_after_minutes:
                out.append({"gap": True, "from": prev["started_at"], "to": b["started_at"],
                            "minutes": round(minutes), "missed_ticks": max(1, round(minutes / 15) - 1)})
        out.append(b)
    return list(reversed(out))


def last_tick_at(log_path=None):
    """Start time of the collector's latest run, from logs/fetch.log, or None.

    Every run logs "<UTC time> credits used in last 24h: ...", including runs that make
    no call because the credit budget is used up, so this shows the loop is alive even
    when no new raw files appear.
    """
    path = Path(log_path or ROOT / "logs" / "fetch.log")
    try:
        lines = path.read_text(errors="replace").splitlines()
    except OSError:
        return None
    for line in reversed(lines):
        if " credits used in last 24h:" in line:
            return _parse_time(line.split(" ", 1)[0])
    return None


def now_utc():
    return datetime.now(timezone.utc)
