"""DuckDB storage: the raw calls, every article in every call with its dedup outcome, and call summaries.

`rebuild()` recreates every table except `call_summaries` and `article_relevance` from data/raw/ (read-only), so
the derived tables are always exactly what the raw files and the dedup rules give. Those two are kept, because
summaries and relevance verdicts cost money.
"""

import json
from pathlib import Path

import duckdb

import collection
from tracker.dedupe import dedupe

ROOT = Path(__file__).resolve().parent.parent
DB_PATH = ROOT / "data" / "news.duckdb"

DERIVED_SCHEMA = """
create table api_calls (
    call_file varchar primary key, fetched_at timestamptz, slot varchar, tickers varchar[],
    endpoint varchar, query varchar, http_status integer, ok boolean, error varchar,
    n_returned integer, raw_json json
);
create table article_calls (
    call_file varchar, slot varchar, position integer, article_id varchar, normalized_title varchar,
    outcome varchar, matched_article_id varchar, title varchar, source_name varchar,
    raw_json json, primary key (call_file, position)
);
create table articles (
    slot varchar, article_id varchar, title varchar, description varchar, url varchar,
    published_at timestamptz, source_name varchar, source_priority bigint, language varchar,
    sentiment_label varchar, duplicate boolean, first_call_file varchar, raw_json json,
    primary key (slot, article_id)
);
"""

SUMMARY_SCHEMA = """
create table if not exists call_summaries (
    call_file varchar primary key, slot varchar, fetched_at timestamptz,
    pub_date_min timestamptz, pub_date_max timestamptz,
    given_ids varchar[], cited_ids varchar[], n_returned integer, possibly_truncated boolean,
    summary varchar, model varchar, input_tokens integer, output_tokens integer,
    cost_usd double, summarized_at timestamptz, summary_version integer
);
alter table call_summaries add column if not exists summary_version integer;
"""


def connect(db_path=DB_PATH, read_only=False):
    return duckdb.connect(str(db_path), read_only=read_only)


RELEVANCE_SCHEMA = """
create table if not exists article_relevance (
    slot varchar, article_id varchar, relevant boolean, category varchar, reason varchar,
    prompt_version integer, model varchar, input_tokens integer, output_tokens integer,
    cost_usd double, judged_at timestamptz, primary key (slot, article_id)
);
"""


def ensure_schema(con):
    con.execute(SUMMARY_SCHEMA)
    con.execute(RELEVANCE_SCHEMA)


def _text(value):
    return value if collection._has_text(value) else None


def _endpoint(record):
    return ((record or {}).get("endpoint") or "").rstrip("/").rsplit("/", 1)[-1] or None


def rebuild(con, raw_dir=None):
    """Drop and recreate api_calls, article_calls and articles from the raw files. Returns row counts."""
    records = collection.load_records(raw_dir)
    rows = dedupe(records)

    calls = []
    for rec in records:
        r = rec["record"] or {}
        params = r.get("params") or {}
        status = r.get("http_status")
        calls.append((rec["call_file"], rec["fetched_at"], rec["slot"], r.get("tickers"), _endpoint(r),
                      params.get("q_in_title") or params.get("market_id") or r.get("query"),
                      status, rec["error"] is None and status == 200, rec["error"],
                      len(rec["articles"]), json.dumps(r) if rec["record"] is not None else None))

    article_calls, articles = [], []
    for row in rows:
        a = row["article"]
        source = a.get("source") if isinstance(a.get("source"), dict) else {}
        source_name = source.get("name") or a.get("source_name")
        raw = json.dumps(a)
        article_calls.append((row["call_file"], row["slot"], row["position"], row["article_id"],
                              row["normalized_title"], row["outcome"], row["matched_article_id"],
                              a.get("title"), source_name, raw))
        if row["outcome"] == "kept":
            sentiment = ((a.get("ai") or {}).get("sentiment") or {}) if isinstance(a.get("ai"), dict) else {}
            articles.append((row["slot"], row["article_id"], a.get("title"),
                             _text(a.get("meta_description") or a.get("description")),
                             a.get("url") or a.get("link"),
                             collection._parse_time(a.get("published_at") or a.get("pubDate")),
                             source_name, source.get("priority"), a.get("language"),
                             sentiment.get("label") if isinstance(sentiment, dict) else None,
                             bool(a.get("duplicate")), row["call_file"], raw))

    con.execute("begin transaction")
    try:
        con.execute("drop table if exists api_calls; drop table if exists article_calls; drop table if exists articles;")
        con.execute(DERIVED_SCHEMA)
        if calls:
            con.executemany("insert into api_calls values (?,?,?,?,?,?,?,?,?,?,?)", calls)
        if article_calls:
            con.executemany("insert into article_calls values (?,?,?,?,?,?,?,?,?,?)", article_calls)
        if articles:
            con.executemany("insert into articles values (?,?,?,?,?,?,?,?,?,?,?,?,?)", articles)
        con.execute("commit")
    except Exception:
        con.execute("rollback")
        raise
    return {"api_calls": len(calls), "article_calls": len(article_calls), "articles": len(articles)}


def kept_ids(con, call_file):
    return [r[0] for r in con.execute(
        "select article_id from article_calls where call_file = ? and outcome = 'kept' order by article_id",
        [call_file]).fetchall()]
