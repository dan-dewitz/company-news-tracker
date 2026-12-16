"""Run by hand: load data/raw/ into DuckDB, dedup per company, judge relevance and summarize new calls with Haiku.

    .venv/bin/python -m tracker.pipeline                 # everything
    .venv/bin/python -m tracker.pipeline --no-summaries  # load, dedup, apply stored verdicts only (free)
    .venv/bin/python -m tracker.pipeline --no-judge      # skip judging; calls with unjudged articles wait
    .venv/bin/python -m tracker.pipeline --limit 3       # at most 3 judge calls and 3 summary calls
    .venv/bin/python -m tracker.pipeline --slot NVDA     # judge and summarize one company only

Reads data/raw/ only. Rebuilds every table in data/news.duckdb except call_summaries and article_relevance.
"""

import argparse
import sys

import duckdb
import pandas as pd

from tracker import call_summaries, db, relevance

OUTCOMES = ["duplicate_flag", "repeat_id", "repeat_title", "off_topic", "kept"]


def funnel(con):
    """One row per company: articles returned, removed by each rule, kept, and summary coverage."""
    counts = con.execute("""
        select slot, count(*) as returned,
            count(*) filter (where outcome = 'duplicate_flag') as duplicate_flag,
            count(*) filter (where outcome = 'repeat_id') as repeat_id,
            count(*) filter (where outcome = 'repeat_title') as repeat_title,
            count(*) filter (where outcome = 'off_topic') as off_topic,
            count(*) filter (where outcome = 'kept') as kept,
            count(distinct call_file) filter (where outcome = 'kept') as calls_with_kept
        from article_calls group by slot
    """).df()
    summaries = con.execute("select slot, count(*) as summaries, coalesce(sum(cost_usd), 0) as cost_usd "
                            "from call_summaries group by slot").df()
    judged = con.execute("""
        select ac.slot,
            count(*) filter (where r.article_id is null) as unjudged,
            count(*) filter (where r.reason like 'not judged:%') as not_judged
        from article_calls ac
        left join article_relevance r
          on r.slot = ac.slot and r.article_id = ac.article_id and r.prompt_version = ?
        where ac.outcome = 'kept' group by ac.slot
    """, [relevance.PROMPT_VERSION]).df()
    judge_cost = con.execute("select slot, sum(cost_usd) as judge_cost_usd from article_relevance group by slot").df()
    pending = pd.Series(call_summaries.calls_needing_summary(con, include_waiting=True), dtype=object)
    pending_slots = con.execute("select slot, count(*) as calls_pending from api_calls where call_file in "
                                "(select unnest(?::varchar[])) group by slot", [list(pending)]).df()
    f = (counts.merge(summaries, on="slot", how="left").merge(pending_slots, on="slot", how="left")
         .merge(judged, on="slot", how="left").merge(judge_cost, on="slot", how="left"))
    for col in ("unjudged", "not_judged"):
        f[col] = f[col].fillna(0).astype(int)
    f["judge_cost_usd"] = f["judge_cost_usd"].fillna(0.0)
    f["calls_pending"] = f["calls_pending"].fillna(0).astype(int)
    f["calls_summarized"] = (f["calls_with_kept"] - f["calls_pending"]).astype(int)
    f["cost_usd"] = f["cost_usd"].fillna(0.0)
    cols = ["slot", "returned", *OUTCOMES, "unjudged", "not_judged", "calls_with_kept", "calls_summarized",
            "calls_pending", "judge_cost_usd", "cost_usd"]
    return f[cols].sort_values("slot").reset_index(drop=True)


def main(argv=None, db_path=db.DB_PATH, raw_dir=None, client=None):
    parser = argparse.ArgumentParser(prog="python -m tracker.pipeline", description=__doc__.split("\n")[0])
    parser.add_argument("--no-summaries", action="store_true",
                        help="load, dedup and apply stored relevance verdicts only; no Claude calls")
    parser.add_argument("--no-judge", action="store_true",
                        help="skip the relevance judge; calls with unjudged articles aren't summarized")
    parser.add_argument("--slot", help="judge and summarize only this company, e.g. NVDA")
    parser.add_argument("--limit", type=int, help="at most this many judge calls and this many summary calls")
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
        judge_run = {"done": 0, "failed": 0, "cost_usd": 0.0}
        run = {"done": 0, "failed": 0, "cost_usd": 0.0}

        def get_client():
            nonlocal client
            call_summaries.setup_log()
            if client is None:
                import anthropic  # only needed when Claude is called

                client = anthropic.Anthropic()
            return client

        if not (args.no_summaries or args.no_judge) and relevance.pairs_needing_verdict(con, args.slot):
            judge_run = relevance.judge_pending(con, get_client(), slot=args.slot, limit=args.limit)
        relevance.apply_verdicts(con)
        if not args.no_summaries and call_summaries.calls_needing_summary(con, args.slot):
            run = call_summaries.summarize_pending(con, get_client(), slot=args.slot, limit=args.limit)
        print()
        print(funnel(con).to_string(index=False, float_format=lambda x: f"{x:.4f}"))
        print()
        print(f"This run: {judge_run['done']} articles judged, {judge_run['failed']} failed, "
              f"cost ${judge_run['cost_usd']:.4f}")
        print(f"          {run['done']} summaries, {run['failed']} failed, cost ${run['cost_usd']:.4f}")
        if run["failed"] or judge_run["failed"]:
            print("Failures are in logs/pipeline.log and are retried on the next run.")
    finally:
        con.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
