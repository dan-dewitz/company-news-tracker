"""Read-only loaders for pipeline_monitor.py. Each opens DuckDB read-only, reads, and closes at once.

Each returns None when the database doesn't exist yet or is locked by a running pipeline.
"""

from pathlib import Path

import duckdb

from tracker import db, pipeline


def _read(db_path, fn):
    db_path = db.DB_PATH if db_path is None else db_path  # resolved at call time, so tests can point it elsewhere
    if not Path(db_path).exists():
        return None
    try:
        con = db.connect(db_path, read_only=True)
    except duckdb.Error:
        return None  # a writer holds the lock (the pipeline is running)
    try:
        return fn(con)
    except duckdb.CatalogException:
        return None  # a first run stopped inside rebuild: tables not built yet
    finally:
        con.close()


def load_funnel(db_path=None):
    return _read(db_path, pipeline.funnel)


def load_title_drops(db_path=None):
    return _read(db_path, lambda con: con.execute("""
        select d.slot, d.title as dropped_title, m.title as matched_title,
               d.source_name as dropped_source, m.source_name as matched_source,
               d.call_file as dropped_call, m.call_file as matched_call
        from article_calls d
        join article_calls m on m.slot = d.slot and m.article_id = d.matched_article_id and m.outcome = 'kept'
        where d.outcome = 'repeat_title'
        order by d.slot, d.call_file, d.position
    """).df())


def load_rejected(db_path=None):
    """Articles the relevance judge rejected, with its category and reason, for checking by eye."""
    return _read(db_path, lambda con: con.execute("""
        select ac.slot, ac.title, ac.source_name, r.category, r.reason, ac.call_file
        from article_calls ac
        join article_relevance r on r.slot = ac.slot and r.article_id = ac.article_id
        where ac.outcome = 'off_topic'
        order by ac.slot, ac.call_file, ac.position
    """).df())


def load_summaries(db_path=None, slot=None):
    return _read(db_path, lambda con: con.execute("""
        select call_file, fetched_at, pub_date_min, pub_date_max, len(given_ids) as n_articles,
               len(cited_ids) as n_cited, possibly_truncated, summary, cost_usd
        from call_summaries where slot = ? order by fetched_at desc nulls last, call_file desc
    """, [slot]).df())


def last_run(db_path=None):
    """The database file's last change: when the pipeline last wrote to it."""
    p = Path(db.DB_PATH if db_path is None else db_path)
    return p.stat().st_mtime if p.exists() else None
