"""One-off NewsData.io test calls, to settle questions before changing fetch.py.

Each call costs 1 credit and is saved to data/probes/ (counted by fetch.py's
daily credit guard).

Usage (key comes from the environment, e.g. via `infisical run --env=dev --`):
    python3 probe.py call <endpoint> key=value [key=value ...]
        e.g. python3 probe.py call api/2/news q=GOOGL language=en
             python3 probe.py call api/2/market q=GOOG
             python3 probe.py call api/1/latest q=Nvidia language=en
    python3 probe.py compare <file_a.json> <file_b.json>
        Article-id overlap between two saved probes (no credits used).
"""

import json
import sys
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

from fetch import ROOT, load_api_key

PROBE_DIR = ROOT / "data" / "probes"


def articles(resp):
    results = resp.get("results") if isinstance(resp, dict) else None
    return results if isinstance(results, list) else []


def article_id(a):
    return a.get("id") or a.get("article_id")  # v2 uses "id", v1 "article_id"


def call(endpoint, params):
    key = load_api_key()
    if not key:
        sys.exit("NEWSDATA_API_KEY not set")
    url = f"https://newsdata.io/{endpoint.strip('/')}?" + urllib.parse.urlencode({"apikey": key, **params})
    try:
        with urllib.request.urlopen(url, timeout=30) as r:
            status, body = r.status, r.read().decode("utf-8")
    except urllib.error.HTTPError as e:
        status, body = e.code, e.read().decode("utf-8", errors="replace")
    except Exception as e:  # don't let the traceback echo the URL (it contains the key)
        sys.exit(f"request failed: {type(e).__name__}")
    try:
        resp = json.loads(body)
    except json.JSONDecodeError:
        resp = {"unparsed_body": body}

    PROBE_DIR.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    label = "_".join(f"{k}-{v}" for k, v in params.items())[:60].replace("/", "-").replace('"', "")
    out = PROBE_DIR / f"{stamp}_{endpoint.strip('/').replace('/', '-')}_{label}.json"
    out.write_text(json.dumps({"endpoint": endpoint, "params": params, "http_status": status,
                               "fetched_at": datetime.now(timezone.utc).isoformat(), "response": resp},
                              ensure_ascii=False, indent=1))

    arts = articles(resp)
    print(f"http {status}, status={resp.get('status')}, {len(arts)} articles -> {out.relative_to(ROOT)}")
    if not arts:
        print(json.dumps(resp, indent=1)[:800])
    for a in arts:
        print(f"  {article_id(a)}  {(a.get('title') or '')[:90]}")
    if arts:
        print("fields:", ", ".join(sorted(arts[0].keys())))


def compare(path_a, path_b):
    a = {article_id(x): x.get("title") for x in articles(json.loads(Path(path_a).read_text())["response"])}
    b = {article_id(x): x.get("title") for x in articles(json.loads(Path(path_b).read_text())["response"])}
    both = a.keys() & b.keys()
    print(f"A: {len(a)} articles, B: {len(b)} articles, shared: {len(both)}")
    for label, only in (("only in A", a.keys() - b.keys()), ("only in B", b.keys() - a.keys())):
        print(f"{label} ({len(only)}):")
        for i in only:
            print(f"  {(a.get(i) or b.get(i) or '')[:90]}")


if __name__ == "__main__":
    if len(sys.argv) >= 3 and sys.argv[1] == "call":
        call(sys.argv[2], dict(p.split("=", 1) for p in sys.argv[3:]))
    elif len(sys.argv) == 4 and sys.argv[1] == "compare":
        compare(sys.argv[2], sys.argv[3])
    else:
        sys.exit(__doc__)
