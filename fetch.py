"""Fetch company news from NewsData.io and save each raw response to disk.

One run = one 15-minute tick = 2 API requests (2 credits), one company each.
Companies are searched by name in article titles (q_in_title) and visited in a
fixed round-robin order, so every company gets the same number of polls per day
no matter how much news it has. Each full pass through the companies alternates
between the /news and /market endpoints, so every company's polls are split
evenly between the two article pools.

Raw responses are written untouched to data/raw/<UTC date>/ so nothing is ever lost;
parsing and loading into DuckDB happens later, separately.

Standard library only (works on Python 3.9+). Usage:
    python3 fetch.py            # one tick: 2 requests
    python3 fetch.py --dry-run  # show what would be fetched, no API calls
"""

import json
import os
import sys
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent
RAW_DIR = ROOT / "data" / "raw"
STATE_FILE = ROOT / "data" / "rotation_state.json"
NEWS_URL = "https://newsdata.io/api/2/news"
MARKET_URL = "https://newsdata.io/api/2/market"
# Alternated once per full pass through COMPANIES (user decision 2026-12-15), to see
# more distinct articles: /market draws on a finance-focused pool, /news on general news.
# Both accept the same company-name q_in_title query.
ENDPOINTS = [NEWS_URL, MARKET_URL]

REQUESTS_PER_TICK = 2

# Sent with every request (each company adds its own q_in_title).
# remove_duplicate=1 (added 2026-12-15 ~04:00 UTC): NewsData drops syndicated copies (articles it
# flags duplicate=true), so the 10 results per credit are distinct articles. Probe: GE's 10
# results went from 5 copies covering 21 min to 0 copies covering ~10.5 h.
SHARED_FILTERS = {"language": "en", "remove_duplicate": "1"}
DAILY_CREDIT_BUDGET = 192  # 96 ticks x 2; the free plan allows 200

# One request per company per turn (11 companies; Alphabet covers GOOGL and GOOG).
# Company names searched in article titles only (q_in_title) on /api/2/news.
# Names, not ticker IDs: user decision 2026-12-15. Probe notes (data/probes/):
#   - "General Electric" matched mostly Portland General Electric -> "GE Aerospace" only
#   - "Exxon" and "ExxonMobil" returned 0 shared articles -> both
#   - "NextEra" also covers every "NextEra Energy" title
#   - priority filters (prioritydomain) are not supported on /api/2/news (HTTP 422)
#   - quotes around two-word names made no difference (2026-12-15 ~17:47 UTC, 3 credits): unquoted
#     Berkshire Hathaway / Eli Lilly / GE Aerospace shared 9-10 of 10 articles with the latest quoted
#     collector call, and every title had the full name. Quotes dropped (user decision, ~18:00 UTC).
#   - broader searches for quiet companies (2026-12-17 ~19:27 UTC, 13 credits; user decision, see
#     docs/superpowers/specs/2026-12-17-search-phrasings-design.md). 82-93% of their returned articles were
#     repeats, so GE, XOM, LLY and NEE add new terms with OR and BRK.B searches plain "Berkshire".
#     In an OR search a two-word name must be quoted: unquoted, `Darren Woods` matched any "Darren".
#     Tried and not used: `Lilly` (Lilly Endowment, people named Lilly), `Buffett OR "Greg Abel"`
#     (Buffett's will, Jimmy Buffett), `industrial gases` (0 of 9 Linde), `senior housing` (0 of 10 Welltower).
# Companies are never combined in one request: 10 articles per request would
# go to whichever company has the most news.
COMPANIES = [
    {"slot": "NVDA", "tickers": ["NVDA"], "params": {"q_in_title": "Nvidia"}},
    {"slot": "BRK.B", "tickers": ["BRK.B"], "params": {"q_in_title": "Berkshire"}},
    {"slot": "GOOGL", "tickers": ["GOOGL", "GOOG"], "params": {"q_in_title": "Alphabet OR Google"}},
    {"slot": "LLY", "tickers": ["LLY"], "params": {"q_in_title": '"Eli Lilly" OR Zepbound OR Mounjaro OR orforglipron'}},
    {"slot": "AMZN", "tickers": ["AMZN"], "params": {"q_in_title": "Amazon OR AWS"}},
    {"slot": "GE", "tickers": ["GE"], "params": {"q_in_title": '"GE Aerospace" OR "CFM International" OR "CFM LEAP" OR GE9X OR GEnx'}},
    {"slot": "WMT", "tickers": ["WMT"], "params": {"q_in_title": "Walmart"}},
    {"slot": "XOM", "tickers": ["XOM"], "params": {"q_in_title": 'ExxonMobil OR Exxon OR "Darren Woods" OR Stabroek'}},
    {"slot": "NEE", "tickers": ["NEE"], "params": {"q_in_title": 'NextEra OR "Florida Power & Light"'}},
    {"slot": "LIN", "tickers": ["LIN"], "params": {"q_in_title": "Linde"}},
    {"slot": "WELL", "tickers": ["WELL"], "params": {"q_in_title": "Welltower"}},
]


def load_api_key():
    key = os.environ.get("NEWSDATA_API_KEY")
    env_file = ROOT / ".env"
    if not key and env_file.exists():
        for line in env_file.read_text().splitlines():
            if line.strip().startswith("NEWSDATA_API_KEY="):
                key = line.split("=", 1)[1].strip().strip('"').strip("'")
    return key


def credit_stamps(now=None):
    """UTC times of the calls still inside the rolling 24 h window, oldest first.

    Each saved response file = one request = one credit; the time comes from the file name.
    """
    cutoff = (now or datetime.now(timezone.utc)) - timedelta(hours=24)
    stamps = []
    probe_files = (ROOT / "data" / "probes").glob("*.json")  # probe.py test calls
    for f in list(RAW_DIR.rglob("*.json")) + list(probe_files):  # raw files live in daily folders
        try:
            stamp = datetime.strptime(f.name[:16], "%Y%m%dT%H%M%SZ").replace(tzinfo=timezone.utc)
        except ValueError:
            continue
        if stamp >= cutoff:
            stamps.append(stamp)
    return sorted(stamps)


def credits_used_last_24h():
    return len(credit_stamps())


def credits_free_at(calls_needed=1, now=None, stamps=None):
    """When the rolling window will have room for `calls_needed` more calls.

    Returns `now` if there is room already. Otherwise the moment enough of the oldest
    calls are 24 h old: the budget is a rolling window, not a reset at midnight.
    """
    now = now or datetime.now(timezone.utc)
    stamps = credit_stamps(now) if stamps is None else sorted(stamps)
    over = len(stamps) + calls_needed - DAILY_CREDIT_BUDGET  # calls that must age out first
    if over <= 0:
        return now
    return stamps[over - 1] + timedelta(hours=24)


def _state():
    return json.loads(STATE_FILE.read_text()) if STATE_FILE.exists() else {}


def next_index():
    return _state().get("next_index", 0) % len(COMPANIES)


def next_pass():
    """Count of completed passes through COMPANIES; its parity picks the endpoint."""
    return _state().get("pass", 0)


def endpoint_for(pass_no):
    return ENDPOINTS[pass_no % len(ENDPOINTS)]


def save_state(i, pass_no):
    STATE_FILE.write_text(json.dumps({"next_index": i % len(COMPANIES), "pass": pass_no}))


def check_last_call(idx, pass_no):
    """Compare the newest saved call with what the rotation state says came last.

    Returns a warning string, or None when they agree (or there is nothing to compare).
    Catches a deleted/reset state file or a run whose state was never saved. It only
    warns: the state file stays the source of truth for what runs next.
    """
    files = sorted(RAW_DIR.rglob("*.json"), key=lambda f: f.name)  # names start with the UTC stamp
    if not files:
        return None
    try:
        last = json.loads(files[-1].read_text())
    except (OSError, json.JSONDecodeError):
        return f"newest raw file {files[-1].name} is unreadable, cannot check the rotation"
    prev_idx = (idx - 1) % len(COMPANIES)
    prev_pass = pass_no if idx > 0 else pass_no - 1  # index 0 next means a pass just ended
    expected = (COMPANIES[prev_idx]["slot"], endpoint_for(prev_pass))
    actual = (last.get("slot"), last.get("endpoint"))
    if actual != expected:
        return (f"rotation mismatch: state expects the last call to be {expected[0]} on {expected[1]}, "
                f"but the newest file {files[-1].name} is {actual[0]} on {actual[1]}")
    return None


def fetch(api_key, endpoint, query):
    params = {"apikey": api_key, **query, **SHARED_FILTERS}
    url = endpoint + "?" + urllib.parse.urlencode(params)
    try:
        with urllib.request.urlopen(url, timeout=30) as resp:
            return resp.status, resp.read().decode("utf-8")
    except urllib.error.HTTPError as e:
        return e.code, e.read().decode("utf-8", errors="replace")
    except urllib.error.URLError as e:
        return None, json.dumps({"status": "error", "network_error": str(e.reason)})
    except Exception as e:  # never let a traceback print the URL (it contains the key)
        return None, json.dumps({"status": "error", "network_error": type(e).__name__})


def main():
    dry_run = "--dry-run" in sys.argv
    RAW_DIR.mkdir(parents=True, exist_ok=True)

    api_key = load_api_key()
    if not api_key and not dry_run:
        sys.exit("NEWSDATA_API_KEY not set (put it in .env or the environment)")

    idx = next_index()
    pass_no = next_pass()
    now = datetime.now(timezone.utc)
    used = credits_used_last_24h()
    print(f"{now.isoformat(timespec='seconds')} credits used in last 24h: {used}/{DAILY_CREDIT_BUDGET}")
    warning = check_last_call(idx, pass_no)
    if warning:
        print(f"  WARNING {warning}")

    for call_no in range(REQUESTS_PER_TICK):  # one after the other, not in parallel
        if used >= DAILY_CREDIT_BUDGET:
            print("  daily budget reached, skipping")
            break
        company = COMPANIES[idx]
        endpoint = endpoint_for(pass_no)
        if dry_run:
            print(f"  [dry-run] would fetch {company['slot']}: {endpoint} {company['params']}")
        else:
            status, body = fetch(api_key, endpoint, company["params"])
            stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
            record = {
                "tick_id": now.strftime("%Y%m%dT%H%M%SZ"),  # shared by both calls of one 15-min tick
                "tick_call": call_no + 1,  # 1st or 2nd call of the tick
                "fetched_at": datetime.now(timezone.utc).isoformat(),
                "slot": company["slot"],
                "tickers": company["tickers"],
                "params": company["params"],
                "shared_filters": SHARED_FILTERS,
                "endpoint": endpoint,
                "http_status": status,
                "response": _parse(body),
            }
            day_dir = RAW_DIR / f"{stamp[:4]}-{stamp[4:6]}-{stamp[6:8]}"  # e.g. data/raw/2026-12-15/
            day_dir.mkdir(parents=True, exist_ok=True)
            out = day_dir / f"{stamp}_{company['slot']}.json"
            out.write_text(json.dumps(record, ensure_ascii=False, indent=1))
            n = len(record["response"].get("results") or []) if isinstance(record["response"], dict) else 0
            print(f"  {company['slot']}: http {status}, {n} articles -> {out.relative_to(ROOT)}")
            used += 1
        idx = (idx + 1) % len(COMPANIES)
        if idx == 0:  # finished a pass: switch endpoint for the next one
            pass_no += 1

    if not dry_run:
        save_state(idx, pass_no)


def _parse(body):
    try:
        return json.loads(body)
    except json.JSONDecodeError:
        return {"unparsed_body": body}


if __name__ == "__main__":
    main()
