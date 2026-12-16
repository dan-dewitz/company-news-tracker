from conftest import art
from tracker import db


def build(raw, tmp_path):
    con = db.connect(tmp_path / "news.duckdb")
    db.ensure_schema(con)
    counts = db.rebuild(con, raw.dir)
    return con, counts


def two_calls(raw):
    raw("20261215T010000Z", "NVDA", [art("a1", "One"), art("a2", "Two")])
    raw("20261215T020000Z", "NVDA", [art("a2", "Two"), art("a3", "Three")])


def test_rebuild_counts(raw, tmp_path):
    two_calls(raw)
    con, counts = build(raw, tmp_path)
    assert counts == {"api_calls": 2, "article_calls": 4, "articles": 3}
    assert con.execute("select count(*) from articles").fetchone()[0] == 3


def test_failed_call_loaded_without_articles(raw, tmp_path):
    raw("20261215T010000Z", "NVDA", [], http_status=429)
    (raw.dir / "2026-12-15" / "20261215T020000Z_AMZN.json").write_text("{not json")
    con, _ = build(raw, tmp_path)
    rows = con.execute("select call_file, ok, error, n_returned from api_calls order by call_file").fetchall()
    assert [r[1] for r in rows] == [False, False]
    assert all(r[2] for r in rows) and all(r[3] == 0 for r in rows)
    assert con.execute("select count(*) from article_calls").fetchone()[0] == 0


def test_rebuild_is_idempotent(raw, tmp_path):
    two_calls(raw)
    con, _ = build(raw, tmp_path)
    q = "select * exclude (raw_json) from article_calls order by call_file, position"
    first = con.execute(q).fetchall()
    db.rebuild(con, raw.dir)
    assert con.execute(q).fetchall() == first


def test_rebuild_keeps_call_summaries(raw, tmp_path):
    two_calls(raw)
    con, _ = build(raw, tmp_path)
    con.execute("insert into call_summaries (call_file, slot, summary) values ('x.json', 'NVDA', 'hi')")
    db.rebuild(con, raw.dir)
    assert con.execute("select summary from call_summaries").fetchall() == [("hi",)]


def test_raw_files_untouched(raw, tmp_path):
    two_calls(raw)
    files = sorted(raw.dir.rglob("*.json"))
    before = [(f.read_bytes(), f.stat().st_mtime_ns) for f in files]
    build(raw, tmp_path)
    assert sorted(raw.dir.rglob("*.json")) == files
    assert [(f.read_bytes(), f.stat().st_mtime_ns) for f in files] == before


def test_kept_ids_sorted(raw, tmp_path):
    raw("20261215T010000Z", "NVDA", [art("b", "B"), art("a", "A"), art("c", "A - X")])
    con, _ = build(raw, tmp_path)
    assert db.kept_ids(con, "20261215T010000Z_NVDA.json") == ["a", "b"]


def test_article_calls_carry_title_and_source(raw, tmp_path):
    raw("20261215T010000Z", "NVDA", [art("a1", "One", source="CNBC")])
    con, _ = build(raw, tmp_path)
    assert con.execute("select title, source_name, outcome from article_calls").fetchone() == ("One", "CNBC", "kept")


def test_rebuild_keeps_article_relevance(raw, tmp_path):
    two_calls(raw)
    con, _ = build(raw, tmp_path)
    con.execute("insert into article_relevance (slot, article_id, relevant, category) values ('NVDA', 'a1', true, 'business')")
    db.rebuild(con, raw.dir)
    assert con.execute("select article_id from article_relevance").fetchall() == [("a1",)]


def test_ensure_schema_adds_version_column(tmp_path):
    con = db.connect(tmp_path / "old.duckdb")
    con.execute("""create table call_summaries (
        call_file varchar primary key, slot varchar, fetched_at timestamptz,
        pub_date_min timestamptz, pub_date_max timestamptz,
        given_ids varchar[], cited_ids varchar[], n_returned integer, possibly_truncated boolean,
        summary varchar, model varchar, input_tokens integer, output_tokens integer,
        cost_usd double, summarized_at timestamptz)""")
    con.execute("insert into call_summaries (call_file, slot, summary) values ('x.json', 'NVDA', 'hi')")
    db.ensure_schema(con)
    db.ensure_schema(con)
    assert con.execute("select summary, summary_version from call_summaries").fetchall() == [("hi", None)]
