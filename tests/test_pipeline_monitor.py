from pathlib import Path

from conftest import art
from tracker import db, pipeline_view


def built(raw, tmp_path):
    path = tmp_path / "news.duckdb"
    con = db.connect(path)
    db.ensure_schema(con)
    db.rebuild(con, raw.dir)
    con.close()
    return path


def test_load_funnel_missing_db_returns_none(tmp_path):
    assert pipeline_view.load_funnel(tmp_path / "nope.duckdb") is None
    assert not (tmp_path / "nope.duckdb").exists()  # never creates the file


def test_load_funnel_locked_returns_none(raw, tmp_path):
    raw("20261215T010000Z", "NVDA", [art("a1", "One")])
    path = built(raw, tmp_path)
    writer = db.connect(path)  # same process: DuckDB refuses a read-only open alongside a writer
    try:
        assert pipeline_view.load_funnel(path) is None
    finally:
        writer.close()


def test_load_title_drops_pairs(raw, tmp_path):
    raw("20261215T010000Z", "NVDA", [art("a1", "Big news - CNBC", source="CNBC")])
    raw("20261215T020000Z", "NVDA", [art("a2", "Big News", source="Yahoo")])
    df = pipeline_view.load_title_drops(built(raw, tmp_path))
    assert len(df) == 1
    row = df.iloc[0]
    assert (row.dropped_title, row.matched_title) == ("Big News", "Big news - CNBC")
    assert (row.dropped_source, row.matched_source) == ("Yahoo", "CNBC")
    assert row.dropped_call < "20261215T030000Z" and row.matched_call.startswith("20261215T01")


def test_load_summaries_for_slot(raw, tmp_path):
    raw("20261215T010000Z", "NVDA", [art("a1", "One")])
    path = built(raw, tmp_path)
    con = db.connect(path)
    con.execute("insert into call_summaries (call_file, slot, summary, given_ids) "
                "values ('20261215T010000Z_NVDA.json', 'NVDA', 'S', ['a1'])")
    con.close()
    df = pipeline_view.load_summaries(path, "NVDA")
    assert list(df.summary) == ["S"]
    assert pipeline_view.load_summaries(path, "AMZN").empty


def test_load_funnel_db_without_derived_tables_returns_none(tmp_path):
    path = tmp_path / "news.duckdb"
    con = db.connect(path)
    db.ensure_schema(con)  # a first run interrupted inside rebuild leaves only call_summaries
    con.close()
    assert pipeline_view.load_funnel(path) is None


def test_load_rejected_lists_off_topic(raw, tmp_path):
    from tracker import relevance
    raw("20261215T010000Z", "AMZN", [art("b1", "Raoni dies", source="AP"), art("b2", "AWS outage")])
    path = built(raw, tmp_path)
    con = db.connect(path)
    relevance.store_verdict(con, "AMZN", "b1", relevance.Verdict(False, "name_clash", "The rainforest.", None))
    relevance.apply_verdicts(con)
    con.close()
    df = pipeline_view.load_rejected(path)
    assert list(df.title) == ["Raoni dies"]
    row = df.iloc[0]
    assert (row.slot, row.source_name, row.category, row.reason) == ("AMZN", "AP", "name_clash", "The rainforest.")
    assert row.call_file == "20261215T010000Z_AMZN.json"


def test_load_funnel_without_relevance_table_returns_none(raw, tmp_path):
    raw("20261215T010000Z", "NVDA", [art("a1", "One")])
    path = built(raw, tmp_path)
    con = db.connect(path)
    con.execute("drop table article_relevance")  # a database built before the judge existed
    con.close()
    assert pipeline_view.load_funnel(path) is None
    assert pipeline_view.load_rejected(path) is None


def test_page_renders_with_rejects(raw, tmp_path, monkeypatch):
    from streamlit.testing.v1 import AppTest
    from tracker import relevance
    raw("20261215T010000Z", "AMZN", [art("b1", "Raoni dies"), art("b2", "AWS outage")])
    raw("20261215T020000Z", "NVDA", [art("a1", "One")])
    path = built(raw, tmp_path)
    con = db.connect(path)
    relevance.store_verdict(con, "AMZN", "b1", relevance.Verdict(False, "name_clash", "The rainforest.", None))
    relevance.apply_verdicts(con)
    con.close()
    monkeypatch.setattr(db, "DB_PATH", path)
    at = AppTest.from_file(str(Path(__file__).resolve().parent.parent / "pipeline_monitor.py"), default_timeout=30).run()
    assert not at.exception
    assert any("Rejected as off-topic (1)" in h.value for h in at.subheader)


def test_call_table_has_no_cited_column(raw, tmp_path, monkeypatch):
    from streamlit.testing.v1 import AppTest
    raw("20261215T010000Z", "NVDA", [art("a1", "One")])
    path = built(raw, tmp_path)
    con = db.connect(path)
    con.execute("insert into call_summaries (call_file, slot, summary, given_ids, possibly_truncated) "
                "values ('20261215T010000Z_NVDA.json', 'NVDA', 'S', ['a1'], false)")
    con.close()
    assert "n_cited" not in pipeline_view.load_summaries(path, "NVDA").columns
    monkeypatch.setattr(db, "DB_PATH", path)
    at = AppTest.from_file(str(Path(__file__).resolve().parent.parent / "pipeline_monitor.py"), default_timeout=30).run()
    assert not at.exception
