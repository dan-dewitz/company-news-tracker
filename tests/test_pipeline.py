from conftest import art
from test_call_summaries import StubClient, ok
from tracker import db, pipeline


def setup(raw):
    raw("20261215T010000Z", "NVDA", [art("a1", "One"), art("a2", "Two - X")])
    raw("20261215T020000Z", "NVDA", [art("a1", "One"), art("a3", "Two"), art("a4", "D", duplicate=True)])
    raw("20261215T030000Z", "AMZN", [art("b1", "Bee")])


def test_funnel_columns_add_up(raw, tmp_path):
    setup(raw)
    con = db.connect(tmp_path / "news.duckdb")
    db.ensure_schema(con)
    db.rebuild(con, raw.dir)
    f = pipeline.funnel(con).set_index("slot")
    nvda = f.loc["NVDA"]
    assert (nvda.returned, nvda.duplicate_flag, nvda.repeat_id, nvda.repeat_title, nvda.kept) == (5, 1, 1, 1, 2)
    assert (f.returned == f.duplicate_flag + f.repeat_id + f.repeat_title + f.kept).all()
    assert (nvda.calls_with_kept, nvda.calls_summarized, nvda.calls_pending) == (1, 0, 1)


def test_no_summaries_makes_no_client_calls(raw, tmp_path):
    setup(raw)
    client = StubClient([ok()])
    code = pipeline.main(["--no-summaries"], db_path=tmp_path / "news.duckdb", raw_dir=raw.dir, client=client)
    assert code == 0 and client.calls == []


def test_main_summarizes_and_reports(raw, tmp_path, capsys):
    setup(raw)
    client = StubClient([ok()])
    code = pipeline.main([], db_path=tmp_path / "news.duckdb", raw_dir=raw.dir, client=client)
    out = capsys.readouterr().out
    assert code == 0 and len(client.calls) == 2
    assert "NVDA" in out and "AMZN" in out and "cost" in out


def test_locked_db_exits_1(raw, tmp_path, capsys, monkeypatch):
    setup(raw)
    import duckdb

    def locked(*a, **k):
        raise duckdb.IOException('Could not set lock on file "news.duckdb": Conflicting lock is held')
    monkeypatch.setattr(db, "connect", locked)
    code = pipeline.main(["--no-summaries"], db_path=tmp_path / "news.duckdb", raw_dir=raw.dir)
    assert code == 1 and "in use" in capsys.readouterr().out
