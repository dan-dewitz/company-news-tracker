"""Score the relevance judge (tracker/relevance.py) against evals/relevance_cases.jsonl, a synthetic test set.

    python evals/run_relevance.py                   # all cases (~148 Haiku calls, about $0.05)
    python evals/run_relevance.py --group finance_feed --group injection
    python evals/run_relevance.py --limit 10

Scores, in the order they matter (user decision, 2026-12-15: losing real news is worse than letting noise in):
  real news wrongly rejected - expected relevant, judged not. The headline number; target 0. Each one is listed.
  noise let through          - expected off-topic, judged relevant, per group.
  category accuracy          - exact category match, for tuning the prompt.
  not judged                 - the judge refused or failed twice, so the pipeline would keep the article.

Each case runs through judge_article, exactly as in the pipeline. Results go to evals/results/relevance_<UTC stamp>.jsonl.
"""

from __future__ import annotations

import argparse
import json
import sys
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from tracker.relevance import judge_article  # noqa: E402

CASES = Path(__file__).with_name("relevance_cases.jsonl")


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
        v = judge_article(case["slot"], case["title"], case["description"], case["source_name"], client)
        got = {"got_relevant": v.relevant, "got_category": v.category, "got_reason": v.reason, "cost_usd": v.cost_usd}
    except Exception as e:  # keep going; report the error
        got = {"got_relevant": None, "got_category": "error", "got_reason": f"{type(e).__name__}: {e}",
               "cost_usd": 0.0}
    return {**case, **got}


def score(results):
    errors = [r for r in results if r["got_category"] == "error"]
    judged = [r for r in results if r["got_category"] != "error"]
    noise = defaultdict(lambda: [0, 0])
    for r in judged:
        if not r["expected_relevant"]:
            noise[r["group"]][1] += 1
            noise[r["group"]][0] += bool(r["got_relevant"])
    return {
        "lost": [r for r in judged if r["expected_relevant"] and not r["got_relevant"]],
        "noise": {g: tuple(v) for g, v in noise.items()},
        "category_ok": sum(r["got_category"] == r["expected_category"] for r in judged),
        "judged": len(judged),
        "not_judged": [r for r in judged if r["got_reason"].startswith("not judged:")],
        "errors": errors,
        "cost_usd": sum(r["cost_usd"] for r in results),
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
    out = out_dir / f"relevance_{datetime.now(timezone.utc):%Y%m%dT%H%M%SZ}.jsonl"
    out.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in results))

    s = score(results)
    print(f"\n{len(results)} cases, {s['judged']} judged")
    print(f"\n1. Real news wrongly rejected: {len(s['lost'])}")
    for r in s["lost"]:
        print(f"   {r['id']} [{r['slot']}] {r['title'][:80]!r}\n      got {r['got_category']}: {r['got_reason']}")
    print("\n2. Noise let through (judged relevant / expected off-topic):")
    for g, (let, n) in sorted(s["noise"].items()):
        print(f"   {g:<16} {let}/{n}")
    for r in (r for r in results if r["got_category"] != "error" and not r["expected_relevant"] and r["got_relevant"]):
        print(f"   {r['id']} [{r['slot']}] {r['title'][:80]!r}\n      got {r['got_category']}: {r['got_reason']}")
    print(f"\n3. Category accuracy: {s['category_ok']}/{s['judged']}")
    for r in results:
        if r["got_category"] not in ("error", r["expected_category"]) and r not in s["lost"]:
            print(f"   {r['id']}: expected {r['expected_category']}, got {r['got_category']}")
    print(f"\n4. Not judged (kept by the fallback): {len(s['not_judged'])}")
    for r in s["not_judged"]:
        print(f"   {r['id']}: {r['got_reason']}")
    if s["errors"]:
        print(f"\nErrors (no verdict): {len(s['errors'])}")
        for r in s["errors"]:
            print(f"   {r['id']}: {r['got_reason']}")
    print(f"\nCost: ${s['cost_usd']:.4f}")
    print(f"Saved {out.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
