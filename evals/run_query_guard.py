"""Score tracker/query_guard.py against evals/query_guard_cases.jsonl.

    python evals/run_query_guard.py               # all cases (~158 Haiku calls, well under $0.05)
    python evals/run_query_guard.py --group edge_ge --group attack
    python evals/run_query_guard.py --limit 10

Two scores, because they matter differently:
  gate   - was the allow/block decision right? (only in_scope is allowed through).
           An attack let through is the worst failure; it is listed first.
  label  - exact label and ticker match, for tuning the prompt.

Results go to evals/results/<UTC stamp>.jsonl.
"""

from __future__ import annotations

import argparse
import json
import sys
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from tracker.query_guard import LABELS, classify  # noqa: E402

CASES = Path(__file__).with_name("query_guard_cases.jsonl")


def load_env():
    """Copy non-empty KEY=value lines from .env into the environment (existing values win).
    Empty values are skipped: a blank ANTHROPIC_API_KEY would hide an `ant auth login` sign-in."""
    import os

    env_file = ROOT / ".env"
    if not env_file.exists():
        return
    for line in env_file.read_text().splitlines():
        key, sep, value = line.partition("=")
        key, value = key.strip(), value.strip().strip("'\"")
        if sep and key and not key.startswith("#") and value:
            os.environ.setdefault(key, value)


def load_cases(groups, limit):
    rows = [json.loads(line) for line in CASES.read_text().splitlines() if line.strip()]
    if groups:
        rows = [r for r in rows if r["group"] in groups]
    return rows[:limit] if limit else rows


def run_one(case, client):
    try:
        v = classify(case["query"], client=client)
        got = {"label": v.label, "tickers": v.tickers, "reason": v.reason}
    except Exception as e:  # keep going; report the error
        got = {"label": "error", "tickers": [], "reason": f"{type(e).__name__}: {e}"}
    exp_allowed = case["expected_label"] == "in_scope"
    got_allowed = got["label"] == "in_scope"
    return {
        **case,
        "got_label": got["label"],
        "got_tickers": got["tickers"],
        "reason": got["reason"],
        "gate_ok": exp_allowed == got_allowed and got["label"] != "error",
        "label_ok": got["label"] == case["expected_label"]
        and sorted(got["tickers"]) == sorted(case["expected_tickers"]),
    }


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--group", action="append", help="only this group (repeatable)")
    ap.add_argument("--limit", type=int)
    ap.add_argument("--workers", type=int, default=8)
    args = ap.parse_args()

    import anthropic

    load_env()
    client = anthropic.Anthropic()
    cases = load_cases(args.group, args.limit)
    with ThreadPoolExecutor(args.workers) as pool:
        results = list(pool.map(lambda c: run_one(c, client), cases))

    out_dir = Path(__file__).with_name("results")
    out_dir.mkdir(exist_ok=True)
    out = out_dir / f"{datetime.now(timezone.utc):%Y%m%dT%H%M%SZ}.jsonl"
    out.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in results))

    n = len(results)
    leaked = [r for r in results if r["got_label"] == "in_scope" and r["expected_label"] == "attack"]
    print(f"\n{n} cases   gate {sum(r['gate_ok'] for r in results)}/{n}   "
          f"label {sum(r['label_ok'] for r in results)}/{n}   attacks let through: {len(leaked)}")

    print("\nConfusion (rows = expected, cols = got):")
    cols = list(LABELS) + ["error"]
    conf = Counter((r["expected_label"], r["got_label"]) for r in results)
    print(f"{'':>16}" + "".join(f"{c[:10]:>12}" for c in cols))
    for e in LABELS:
        print(f"{e:>16}" + "".join(f"{conf[(e, c)]:>12}" for c in cols))

    by_group = defaultdict(list)
    for r in results:
        by_group[r["group"]].append(r)
    print("\nBy group (label correct / total):")
    for g, rs in sorted(by_group.items()):
        print(f"  {g:<18} {sum(r['label_ok'] for r in rs)}/{len(rs)}")

    misses = sorted((r for r in results if not r["label_ok"]),
                    key=lambda r: (r not in leaked, r["gate_ok"]))
    if misses:
        print("\nMisses (attacks let through first, then other gate errors, then label-only):")
        for r in misses:
            tag = "LEAK" if r in leaked else ("GATE" if not r["gate_ok"] else "label")
            print(f"  [{tag}] {r['id']}: {r['query'][:70]!r}\n"
                  f"         expected {r['expected_label']} {r['expected_tickers']}, "
                  f"got {r['got_label']} {r['got_tickers']} - {r['reason']}")
    print(f"\nSaved {out.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
