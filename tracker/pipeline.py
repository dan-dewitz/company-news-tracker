"""Run by hand: load data/raw/ into DuckDB, dedup per company, and summarize new calls with Haiku.

    .venv/bin/python -m tracker.pipeline                 # everything
    .venv/bin/python -m tracker.pipeline --no-summaries  # load and dedup only (free)
    .venv/bin/python -m tracker.pipeline --limit 3       # at most 3 Haiku calls
    .venv/bin/python -m tracker.pipeline --slot NVDA     # summarize one company only

Reads data/raw/ only. Rebuilds every table in data/news.duckdb except call_summaries.
"""

import argparse
import sys

import duckdb
import pandas as pd

from tracker import call_summaries, db

OUTCOMES = ["duplicate_flag", "repeat_id", "repeat_title", "kept"]


def funnel(con):
    """One row per company: articles returned, removed by each rule, kept, and summary coverage."""
    counts = con.execute("""
        select slot, count(*) as returned,
            count(*) filter (where outcome = 'duplicate_flag') as duplicate_flag,
            count(*) filter (where outcome = 'repeat_id') as repeat_id,
            count(*) filter (where outcome = 'repeat_title') as repeat_title,
            count(*) filter (where outcome = 'kept') as kept,
            count(distinct call_file) filter (where outcome = 'kept') as calls_with_kept
        from article_calls group by slot
    """).df()
    summaries = con.execute("select slot, count(*) as summaries, coalesce(sum(cost_usd), 0) as cost_usd "
                            "from call_summaries group by slot").df()
    pending = pd.Series(call_summaries.calls_needing_summary(con), dtype=object)
    pending_slots = con.execute("select slot, count(*) as calls_pending from api_calls where call_file in "
                                "(select unnest(?::varchar[])) group by slot", [list(pending)]).df()
    f = counts.merge(summaries, on="slot", how="left").merge(pending_slots, on="slot", how="left")
    f["calls_pending"] = f["calls_pending"].fillna(0).astype(int)
    f["calls_summarized"] = (f["calls_with_kept"] - f["calls_pending"]).astype(int)
    f["cost_usd"] = f["cost_usd"].fillna(0.0)
    cols = ["slot", "returned", *OUTCOMES, "calls_with_kept", "calls_summarized", "calls_pending", "cost_usd"]
    return f[cols].sort_values("slot").reset_index(drop=True)


def main(argv=None, db_path=db.DB_PATH, raw_dir=None, client=None):
    parser = argparse.ArgumentParser(prog="python -m tracker.pipeline", description=__doc__.split("\n")[0])
    parser.add_argument("--no-summaries", action="store_true", help="load and dedup only; no Claude calls")
    parser.add_argument("--slot", help="summarize only this company, e.g. NVDA")
    parser.add_argument("--limit", type=int, help="at most this many summary calls")
    args = parser.parse_args(argv)

    try:
        con = db.connect(db_path)
    except duckdb.IOException as exc:
        if "lock" not in str(exc).lower():
            raise
        print("Database is in use (close pipeline_monitor.py) and try again.")
        return 1

    try:
        db.ensure_schema(con)
        counts = db.rebuild(con, raw_dir)
        print(f"Loaded {counts['api_calls']} calls, {counts['article_calls']} articles in calls, "
              f"{counts['articles']} kept.")
        run = {"done": 0, "failed": 0, "cost_usd": 0.0}
        if not args.no_summaries and call_summaries.calls_needing_summary(con, args.slot):
            call_summaries.setup_log()
            if client is None:
                import anthropic  # only needed when summaries run

                client = anthropic.Anthropic()
            run = call_summaries.summarize_pending(con, client, slot=args.slot, limit=args.limit)
        print()
        print(funnel(con).to_string(index=False, float_format=lambda x: f"{x:.4f}"))
        print()
        print(f"This run: {run['done']} summaries, {run['failed']} failed, cost ${run['cost_usd']:.4f}")
        if run["failed"]:
            print("Failures are in logs/pipeline.log and are retried on the next run.")
    finally:
        con.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
