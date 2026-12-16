"""Check a sample of the per-call news summaries for grounding: is every claim in a summary backed by the articles
it was written from? Design: docs/superpowers/specs/2026-12-16-summary-grounding-eval-design.md.

    python evals/run_summary_grounding.py                 # 3 summaries per company (33 judge calls)
    python evals/run_summary_grounding.py --limit 3       # a cheap first look
    python evals/run_summary_grounding.py --slot NVDA --per-slot 5

A stronger model than the summarizer reads each summary next to exactly the article text the summarizer saw
(title and description, built by tracker.call_summaries), splits it into claims and marks each supported,
partial or unsupported. Only current summaries are graded, and the sample is fixed by --seed, so runs compare.
The database is only read. Results go to evals/results/summary_grounding_<UTC stamp>.jsonl.
"""

from __future__ import annotations

import random
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from tracker import call_summaries as cs  # noqa: E402
from tracker.query_guard import COMPANIES  # noqa: E402


def sample_summaries(con, per_slot=3, seed=0, slots=None):
    """Up to per_slot current summaries per company, each with the articles it was written from.

    Seeded per company, so one company's sample stays the same when another company's summaries change.
    """
    items = []
    for slot in slots or list(COMPANIES):
        rows = sorted(cs.current_summaries(con, slot), key=lambda r: r["call_file"])
        for r in random.Random(f"{seed}:{slot}").sample(rows, min(per_slot, len(rows))):
            items.append({"call_file": r["call_file"], "slot": slot, "fetched_at": r["fetched_at"],
                          "summary": r["summary"], "articles": cs.call_articles(con, r["call_file"])})
    return items


def judge_prompt(item):
    company = COMPANIES.get(item["slot"], item["slot"])
    return (f"Company: {company} ({item['slot']})\n\n"
            f"The articles the summary was written from:\n{cs._articles_block(item['articles'])}\n\n"
            f"The summary to check:\n<summary>\n{item['summary']}\n</summary>")
