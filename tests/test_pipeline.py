from conftest import art
from test_call_summaries import StubClient, ok
from test_relevance import reply, store
from tracker import db, pipeline, relevance


class DualClient:
    """Answers judge prompts with `judge` and summary prompts with `summary`, told apart by the system prompt."""

    def __init__(self, judge=None, summary=None):
        self.judge, self.summary = judge or reply(), summary or ok()
        self.judge_calls, self.summary_calls = [], []
        self.messages = self

    def create(self, **kwargs):
        if kwargs["system"] == relevance.SYSTEM_PROMPT:
            self.judge_calls.append(kwargs)
            return StubClient([self.judge]).create(**kwargs)
        self.summary_calls.append(kwargs)
        return StubClient([self.summary]).create(**kwargs)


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
    assert (f.returned == f.duplicate_flag + f.repeat_id + f.repeat_title + f.off_topic + f.kept).all()
    assert (nvda.calls_with_kept, nvda.calls_summarized, nvda.calls_pending) == (1, 0, 1)


def test_no_summaries_makes_no_client_calls(raw, tmp_path):
    setup(raw)
    client = DualClient()
    code = pipeline.main(["--no-summaries"], db_path=tmp_path / "news.duckdb", raw_dir=raw.dir, client=client)
    assert code == 0 and client.judge_calls == [] and client.summary_calls == []


def test_main_judges_then_summarizes(raw, tmp_path, capsys):
    setup(raw)
    client = DualClient()
    code = pipeline.main([], db_path=tmp_path / "news.duckdb", raw_dir=raw.dir, client=client)
    out = capsys.readouterr().out
    assert code == 0 and len(client.judge_calls) == 3 and len(client.summary_calls) == 2
    assert "NVDA" in out and "AMZN" in out and "judged" in out and "summaries" in out and "cost" in out


def built(raw, tmp_path):
    setup(raw)
    con = db.connect(tmp_path / "news.duckdb")
    db.ensure_schema(con)
    db.rebuild(con, raw.dir)
    return con


def test_funnel_counts_off_topic_and_unjudged(raw, tmp_path):
    con = built(raw, tmp_path)
    store(con, "NVDA", "a1")
    store(con, "NVDA", "a2", False, "name_clash")
    relevance.store_verdict(con, "AMZN", "b1", relevance.Verdict(True, "other", "not judged: refusal", None))
    relevance.apply_verdicts(con)
    f = pipeline.funnel(con).set_index("slot")
    assert (f.loc["NVDA"].off_topic, f.loc["NVDA"].kept, f.loc["NVDA"].unjudged) == (1, 1, 0)
    assert (f.loc["AMZN"].off_topic, f.loc["AMZN"].unjudged, f.loc["AMZN"].not_judged) == (0, 0, 1)
    assert (f.returned == f.duplicate_flag + f.repeat_id + f.repeat_title + f.off_topic + f.kept).all()


def test_funnel_unjudged_and_waiting_calls_pending(raw, tmp_path):
    con = built(raw, tmp_path)
    f = pipeline.funnel(con).set_index("slot")
    assert (f.loc["NVDA"].unjudged, f.loc["NVDA"].calls_pending, f.loc["AMZN"].unjudged) == (2, 1, 1)


def test_no_judge_skips_judging_and_summaries_wait(raw, tmp_path):
    setup(raw)
    client = DualClient()
    code = pipeline.main(["--no-judge"], db_path=tmp_path / "news.duckdb", raw_dir=raw.dir, client=client)
    assert code == 0 and client.judge_calls == [] and client.summary_calls == []


def test_rejected_all_articles_no_summary(raw, tmp_path):
    setup(raw)
    client = DualClient(judge=reply(False, "name_clash"))
    pipeline.main([], db_path=tmp_path / "news.duckdb", raw_dir=raw.dir, client=client)
    con = db.connect(tmp_path / "news.duckdb")
    f = pipeline.funnel(con)
    assert client.summary_calls == [] and f.kept.sum() == 0 and f.calls_with_kept.sum() == 0


def test_locked_db_exits_1(raw, tmp_path, capsys, monkeypatch):
    setup(raw)
    import duckdb

    def locked(*a, **k):
        raise duckdb.IOException('Could not set lock on file "news.duckdb": Conflicting lock is held')
    monkeypatch.setattr(db, "connect", locked)
    code = pipeline.main(["--no-summaries"], db_path=tmp_path / "news.duckdb", raw_dir=raw.dir)
    assert code == 1 and "in use" in capsys.readouterr().out
