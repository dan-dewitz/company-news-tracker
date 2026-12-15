"""Fetch company news from NewsData.io and save each raw response to disk.

One run = one 15-minute tick = 2 API requests (2 credits), one company each.
Companies are visited in a fixed round-robin order, so every company gets the
same number of polls per day no matter how much news it has.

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
API_URL = "https://newsdata.io/api/2/news"
QUERY_PARAM = "q_in_title"  # title-only match: plain q matched mostly off-topic articles in probes

REQUESTS_PER_TICK = 2
DAILY_CREDIT_BUDGET = 192  # 96 ticks x 2; the free plan allows 200

# One query per company (11 companies; Alphabet covers GOOGL and GOOG).
# Searched in titles only (q_in_title). Probes showed GOOGL and GOOG queries
# return overlapping, loosely matched articles, so Alphabet is one slot.
COMPANIES = [
    {"slot": "NVDA", "tickers": ["NVDA"], "q": "Nvidia"},
    {"slot": "BRK.B", "tickers": ["BRK.B"], "q": '"Berkshire Hathaway"'},
    {"slot": "GOOGL", "tickers": ["GOOGL", "GOOG"], "q": "Alphabet OR Google"},
    {"slot": "LLY", "tickers": ["LLY"], "q": '"Eli Lilly"'},
    {"slot": "AMZN", "tickers": ["AMZN"], "q": "Amazon"},
    {"slot": "GE", "tickers": ["GE"], "q": '"GE Aerospace"'},
    {"slot": "WMT", "tickers": ["WMT"], "q": "Walmart"},
    {"slot": "XOM", "tickers": ["XOM"], "q": "ExxonMobil OR Exxon"},
    {"slot": "NEE", "tickers": ["NEE"], "q": "NextEra"},
    {"slot": "LIN", "tickers": ["LIN"], "q": "Linde"},
    {"slot": "WELL", "tickers": ["WELL"], "q": "Welltower"},
]


def load_api_key():
    key = os.environ.get("NEWSDATA_API_KEY")
    env_file = ROOT / ".env"
    if not key and env_file.exists():
        for line in env_file.read_text().splitlines():
            if line.strip().startswith("NEWSDATA_API_KEY="):
                key = line.split("=", 1)[1].strip().strip('"').strip("'")
    return key


def credits_used_last_24h():
    """Each saved response file = one request = one credit."""
    cutoff = datetime.now(timezone.utc) - timedelta(hours=24)
    used = 0
    probe_files = (ROOT / "data" / "probes").glob("*.json")  # probe.py test calls
    for f in list(RAW_DIR.rglob("*.json")) + list(probe_files):  # raw files live in daily folders
        try:
            stamp = datetime.strptime(f.name[:16], "%Y%m%dT%H%M%SZ").replace(tzinfo=timezone.utc)
        except ValueError:
            continue
        if stamp >= cutoff:
            used += 1
    return used


def next_index():
    if STATE_FILE.exists():
        return json.loads(STATE_FILE.read_text()).get("next_index", 0) % len(COMPANIES)
    return 0


def save_index(i):
    STATE_FILE.write_text(json.dumps({"next_index": i % len(COMPANIES)}))


def fetch(api_key, q):
    params = {"apikey": api_key, QUERY_PARAM: q, "language": "en"}
    url = API_URL + "?" + urllib.parse.urlencode(params)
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
    now = datetime.now(timezone.utc)
    used = credits_used_last_24h()
    print(f"{now.isoformat(timespec='seconds')} credits used in last 24h: {used}/{DAILY_CREDIT_BUDGET}")

    for _ in range(REQUESTS_PER_TICK):
        if used >= DAILY_CREDIT_BUDGET:
            print("  daily budget reached, skipping")
            break
        company = COMPANIES[idx]
        if dry_run:
            print(f"  [dry-run] would fetch {company['slot']}: q={company['q']}")
        else:
            status, body = fetch(api_key, company["q"])
            stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
            record = {
                "fetched_at": datetime.now(timezone.utc).isoformat(),
                "slot": company["slot"],
                "tickers": company["tickers"],
                "query": company["q"],
                "query_param": QUERY_PARAM,
                "endpoint": API_URL,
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

    if not dry_run:
        save_index(idx)


def _parse(body):
    try:
        return json.loads(body)
    except json.JSONDecodeError:
        return {"unparsed_body": body}


if __name__ == "__main__":
    main()
