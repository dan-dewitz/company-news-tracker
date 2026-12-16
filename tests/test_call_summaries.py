import json
from types import SimpleNamespace

import pytest

from conftest import art
from tracker import call_summaries as cs
from tracker import db


class StubClient:
    """Stands in for anthropic.Anthropic(). `replies` is a list of (reply, stop_reason) used in turn."""

    def __init__(self, replies):
        self.replies, self.calls = list(replies), []
        self.messages = self

    def create(self, **kwargs):
        self.calls.append(kwargs)
        reply, stop = self.replies.pop(0) if len(self.replies) > 1 else self.replies[0]
        text = reply if isinstance(reply, str) else json.dumps(reply)
        return SimpleNamespace(stop_reason=stop, content=[SimpleNamespace(type="text", text=text)],
                               usage=SimpleNamespace(input_tokens=1000, output_tokens=200))


def ok(summary="Something happened."):
    return ({"summary": summary}, "end_turn")


@pytest.fixture
def con(tmp_path):
    c = db.connect(tmp_path / "news.duckdb")
    db.ensure_schema(c)
    return c


def judge_all_relevant(con):
    """Store a current 'business' verdict for every kept pair, so summaries don't wait for the judge."""
    from tracker import relevance
    for slot, article_id in relevance.pairs_needing_verdict(con):
        relevance.store_verdict(con, slot, article_id, relevance.Verdict(True, "business", "test", relevance.MODEL))


def load(con, raw):
    db.rebuild(con, raw.dir)
    judge_all_relevant(con)


def test_needs_summary_skips_calls_with_nothing_kept(raw, con):
    raw("20261215T010000Z", "NVDA", [art("a1", "One")])
    raw("20261215T020000Z", "NVDA", [art("a1", "One")])
    load(con, raw)
    assert cs.calls_needing_summary(con) == ["20261215T010000Z_NVDA.json"]


def test_summary_stored_with_ids_and_cost(raw, con):
    raw("20261215T010000Z", "NVDA", [art("a1", "One"), art("a2", "Two")])
    load(con, raw)
    result = cs.summarize_pending(con, StubClient([ok()]))
    assert result["done"] == 1
    row = con.execute("select given_ids, summary_version, summary, cost_usd, model from call_summaries").fetchone()
    assert row[0] == ["a1", "a2"] and row[1] == cs.SUMMARY_VERSION and row[2] == "Something happened."
    assert row[3] == pytest.approx(cs.cost_usd(1000, 200)) and row[4] == cs.MODEL


def test_current_summary_not_redone(raw, con):
    raw("20261215T010000Z", "NVDA", [art("a1", "One")])
    load(con, raw)
    cs.summarize_pending(con, StubClient([ok()]))
    client = StubClient([ok()])
    cs.summarize_pending(con, client)
    assert client.calls == []


def test_stale_summary_redone(raw, con):
    raw("20261215T010000Z", "NVDA", [art("a1", "One")])
    load(con, raw)
    cs.store_summary(con, {"call_file": "20261215T010000Z_NVDA.json", "slot": "NVDA", "given_ids": ["old"],
                           "summary": "old", "summary_version": cs.SUMMARY_VERSION})
    assert cs.calls_needing_summary(con) == ["20261215T010000Z_NVDA.json"]


@pytest.mark.parametrize("reply", [(ok()[0], "refusal"), (ok()[0], "max_tokens"), ("not json", "end_turn")])
def test_bad_replies_store_nothing(raw, con, reply):
    raw("20261215T010000Z", "NVDA", [art("a1", "One")])
    load(con, raw)
    assert cs.summarize_call(con, "20261215T010000Z_NVDA.json", StubClient([reply])) is None
    result = cs.summarize_pending(con, StubClient([reply]))
    assert result == {"done": 0, "failed": 1, "cost_usd": 0.0}
    assert con.execute("select count(*) from call_summaries").fetchone()[0] == 0


def test_failure_midway_keeps_earlier_summaries(raw, con):
    for h, aid in (("01", "a1"), ("02", "a2"), ("03", "a3")):
        raw(f"20261215T{h}0000Z", "NVDA", [art(aid, aid)])
    load(con, raw)
    client = StubClient([ok(), ("bad", "end_turn"), ok()])
    result = cs.summarize_pending(con, client)
    assert (result["done"], result["failed"]) == (2, 1)
    assert con.execute("select count(*) from call_summaries").fetchone()[0] == 2
    assert cs.calls_needing_summary(con) == ["20261215T020000Z_NVDA.json"]


def test_limit_and_slot(raw, con):
    raw("20261215T010000Z", "NVDA", [art("a1", "One")])
    raw("20261215T020000Z", "AMZN", [art("b1", "Bee")])
    raw("20261215T030000Z", "NVDA", [art("a2", "Two")])
    load(con, raw)
    client = StubClient([ok()])
    cs.summarize_pending(con, client, limit=1)
    assert len(client.calls) == 1
    assert cs.calls_needing_summary(con, slot="NVDA") == ["20261215T030000Z_NVDA.json"]


def test_possibly_truncated(raw, con):
    raw("20261215T010000Z", "NVDA", [art(f"a{i}", f"T{i}") for i in range(10)])
    raw("20261215T020000Z", "NVDA", [art("a0", "T0")] + [art(f"b{i}", f"U{i}") for i in range(9)])
    load(con, raw)
    cs.summarize_pending(con, StubClient([ok()]))
    got = dict(con.execute("select call_file, possibly_truncated from call_summaries").fetchall())
    assert got == {"20261215T010000Z_NVDA.json": True, "20261215T020000Z_NVDA.json": False}


def test_pub_range_stored(raw, con):
    raw("20261215T010000Z", "NVDA", [art("a1", "One", published="2026-12-15T05:00:00Z"),
                                     art("a2", "Two", published="2026-12-15T07:00:00Z")])
    load(con, raw)
    cs.summarize_pending(con, StubClient([ok()]))
    lo, hi = con.execute("select pub_date_min, pub_date_max from call_summaries").fetchone()
    assert (hi - lo).total_seconds() == 7200


def test_articles_sent_inside_tags(raw, con):
    raw("20261215T010000Z", "NVDA", [art("a1", "Nvidia beats estimates")])
    load(con, raw)
    client = StubClient([ok()])
    cs.summarize_pending(con, client)
    msg = client.calls[0]["messages"][0]["content"]
    assert "<articles>" in msg and "Nvidia beats estimates" in msg and "a1" in msg
    assert client.calls[0]["output_config"]["effort"] == "low"


def test_cost_usd():
    assert cs.cost_usd(1_000_000, 1_000_000) == pytest.approx(0.60)






# ---- loading summaries for the answer step ------------------------------------

def three_nvda(raw, con, summarize=2, truncated_first=False):
    first = [art(f"a{i}", f"A{i}") for i in range(10)] if truncated_first else [art("a1", "One")]
    raw("20261215T010000Z", "NVDA", first)
    raw("20261215T020000Z", "NVDA", [art("b1", "Bee")])
    raw("20261215T030000Z", "NVDA", [art("c1", "Cee")])
    load(con, raw)
    for cf in ["20261215T010000Z_NVDA.json", "20261215T020000Z_NVDA.json"][:summarize]:
        row = cs.summarize_call(con, cf, StubClient([ok()]))
        cs.store_summary(con, row)


def test_current_summaries_newest_first(raw, con):
    three_nvda(raw, con)
    got = cs.current_summaries(con, "NVDA")
    assert [s["call_file"] for s in got] == ["20261215T020000Z_NVDA.json", "20261215T010000Z_NVDA.json"]
    assert got[0]["n_articles"] == 1 and got[0]["summary"] == "Something happened."
    assert set(got[0]) == {"call_file", "fetched_at", "pub_date_min", "pub_date_max", "possibly_truncated",
                           "n_articles", "summary"}


def test_current_summaries_only_this_slot(raw, con):
    three_nvda(raw, con)
    assert cs.current_summaries(con, "AMZN") == []


def test_stale_summary_not_current(raw, con):
    three_nvda(raw, con, summarize=0)
    cs.store_summary(con, {"call_file": "20261215T010000Z_NVDA.json", "slot": "NVDA", "given_ids": ["old"],
                           "summary": "old", "summary_version": cs.SUMMARY_VERSION})
    assert cs.current_summaries(con, "NVDA") == []


def test_summary_without_kept_articles_not_current(raw, con):
    raw("20261215T010000Z", "NVDA", [art("a1", "One")])
    raw("20261215T020000Z", "NVDA", [art("a1", "One")])  # all repeat_id: nothing kept
    load(con, raw)
    cs.store_summary(con, {"call_file": "20261215T020000Z_NVDA.json", "slot": "NVDA", "given_ids": [],
                           "summary": "left over", "summary_version": cs.SUMMARY_VERSION})
    assert cs.current_summaries(con, "NVDA") == []




def test_limit(raw, con):
    three_nvda(raw, con)
    cs.store_summary(con, cs.summarize_call(con, "20261215T030000Z_NVDA.json", StubClient([ok()])))
    got = cs.current_summaries(con, "NVDA", limit=2)
    assert [s["call_file"][:16] for s in got] == ["20261215T030000Z", "20261215T020000Z"]


def test_coverage_counts(raw, con):
    three_nvda(raw, con, truncated_first=True)  # call 1 has 10 new articles -> possibly_truncated
    first = cs.summarize_call(con, "20261215T010000Z_NVDA.json", StubClient([ok()]))
    cs.store_summary(con, first)
    got = cs.coverage(con, "NVDA")
    latest = con.execute("select fetched_at from api_calls where call_file = '20261215T020000Z_NVDA.json'").fetchone()[0]
    assert got == {"n_summaries": 2, "n_pending": 1, "n_sample": 1, "latest_poll": latest, "n_articles": 11}


def test_coverage_counts_calls_waiting_for_the_judge(raw, con):
    raw("20261215T010000Z", "NVDA", [art("a1", "One")])
    db.rebuild(con, raw.dir)  # no verdicts stored: the call waits for the judge
    assert cs.coverage(con, "NVDA")["n_pending"] == 1


# ---- no citations, versions, collection-time window ---------------------------

def test_summary_has_no_citations(raw, con):
    raw("20261215T010000Z", "NVDA", [art("a1", "One")])
    load(con, raw)
    row = cs.summarize_call(con, "20261215T010000Z_NVDA.json", StubClient([ok()]))
    assert "cited_ids" not in row and row["summary_version"] == cs.SUMMARY_VERSION
    assert "article_ids" not in cs.OUTPUT_SCHEMA["properties"] and "article_ids" not in cs.SYSTEM_PROMPT


def test_blank_summary_is_a_failure(raw, con):
    raw("20261215T010000Z", "NVDA", [art("a1", "One")])
    load(con, raw)
    assert cs.summarize_call(con, "20261215T010000Z_NVDA.json", StubClient([({"summary": "  "}, "end_turn")])) is None
    assert con.execute("select count(*) from call_summaries").fetchone()[0] == 0


@pytest.mark.parametrize("version", [1, None])
def test_old_version_summary_is_redone_and_not_current(raw, con, version):
    raw("20261215T010000Z", "NVDA", [art("a1", "One")])
    load(con, raw)
    cs.store_summary(con, {"call_file": "20261215T010000Z_NVDA.json", "slot": "NVDA", "given_ids": ["a1"],
                           "summary": "cited", "summary_version": version})
    assert cs.calls_needing_summary(con) == ["20261215T010000Z_NVDA.json"]
    assert cs.current_summaries(con, "NVDA") == []


def fetched(con, call_file):
    return con.execute("select fetched_at from api_calls where call_file = ?", [call_file]).fetchone()[0]


def test_since_filters_current_and_pending(raw, con):
    three_nvda(raw, con)
    since = fetched(con, "20261215T020000Z_NVDA.json")
    assert [s["call_file"] for s in cs.current_summaries(con, "NVDA", since=since)] == ["20261215T020000Z_NVDA.json"]
    assert cs.coverage(con, "NVDA", since)["n_pending"] == 1
    assert cs.calls_needing_summary(con, since=since) == ["20261215T030000Z_NVDA.json"]


def test_since_boundary_is_inclusive(raw, con):
    three_nvda(raw, con)
    since = fetched(con, "20261215T010000Z_NVDA.json")
    assert len(cs.current_summaries(con, "NVDA", since=since)) == 2


def test_current_summary_counts_articles(raw, con):
    three_nvda(raw, con)
    assert [s["n_articles"] for s in cs.current_summaries(con, "NVDA")] == [1, 1]
    assert cs.coverage(con, "NVDA")["n_articles"] == 2


def test_window_end_is_newest_poll_of_any_company(raw, con):
    db.rebuild(con, raw.dir)
    assert cs.window_end(con) is None
    raw("20261215T010000Z", "NVDA", [art("a1", "One")])
    raw("20261215T050000Z", "WMT", [art("w1", "Labels")])
    load(con, raw)
    assert cs.window_end(con) == fetched(con, "20261215T050000Z_WMT.json")


def test_call_articles_kept_in_position_order(raw, con):
    raw("20261215T010000Z", "NVDA", [art("a2", "Earlier")])
    raw("20261215T020000Z", "NVDA", [art("a3", "Three"), art("a2", "Earlier"), art("a1", "One")])
    load(con, raw)
    got = cs.call_articles(con, "20261215T020000Z_NVDA.json")
    assert [a["article_id"] for a in got] == ["a3", "a1"]
    assert set(got[0]) == {"article_id", "title", "description", "published_at", "source_name", "sentiment_label"}
