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


def ok(ids=("a1",), summary="Something happened."):
    return ({"summary": summary, "article_ids": list(ids)}, "end_turn")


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
    result = cs.summarize_pending(con, StubClient([ok(["a1", "zzz"])]))
    assert result["done"] == 1
    row = con.execute("select given_ids, cited_ids, summary, cost_usd, model from call_summaries").fetchone()
    assert row[0] == ["a1", "a2"] and row[1] == ["a1"] and row[2] == "Something happened."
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
                           "cited_ids": [], "summary": "old"})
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
    client = StubClient([ok(["a1"]), ("bad", "end_turn"), ok(["a3"])])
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
    cs.summarize_pending(con, StubClient([ok(["a0", "b0"])]))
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


def test_summary_citing_nothing_is_a_failure(raw, con):
    raw("20261215T010000Z", "NVDA", [art("a1", "One")])
    load(con, raw)
    for cited in ([], ["zzz"]):  # nothing cited, or only ids it wasn't given
        assert cs.summarize_call(con, "20261215T010000Z_NVDA.json", StubClient([ok(cited)])) is None
    assert con.execute("select count(*) from call_summaries").fetchone()[0] == 0


def test_stored_summary_citing_nothing_is_redone(raw, con):
    raw("20261215T010000Z", "NVDA", [art("a1", "One")])
    load(con, raw)
    cs.store_summary(con, {"call_file": "20261215T010000Z_NVDA.json", "slot": "NVDA", "given_ids": ["a1"],
                           "cited_ids": [], "summary": "cut off and a"})
    assert cs.calls_needing_summary(con) == ["20261215T010000Z_NVDA.json"]


# ---- loading summaries for the answer step ------------------------------------

def three_nvda(raw, con, summarize=2, truncated_first=False):
    first = [art(f"a{i}", f"A{i}") for i in range(10)] if truncated_first else [art("a1", "One")]
    raw("20261215T010000Z", "NVDA", first)
    raw("20261215T020000Z", "NVDA", [art("b1", "Bee")])
    raw("20261215T030000Z", "NVDA", [art("c1", "Cee")])
    load(con, raw)
    for cf, cited in list(zip(["20261215T010000Z_NVDA.json", "20261215T020000Z_NVDA.json"],
                              [["a1"], ["b1"]]))[:summarize]:
        row = cs.summarize_call(con, cf, StubClient([ok(cited)]))
        cs.store_summary(con, row)


def test_current_summaries_newest_first(raw, con):
    three_nvda(raw, con)
    got = cs.current_summaries(con, "NVDA")
    assert [s["call_file"] for s in got] == ["20261215T020000Z_NVDA.json", "20261215T010000Z_NVDA.json"]
    assert got[0]["cited_ids"] == ["b1"] and got[0]["summary"] == "Something happened."
    assert set(got[0]) == {"call_file", "fetched_at", "pub_date_min", "pub_date_max", "possibly_truncated",
                           "cited_ids", "summary"}


def test_current_summaries_only_this_slot(raw, con):
    three_nvda(raw, con)
    assert cs.current_summaries(con, "AMZN") == []


def test_stale_summary_not_current(raw, con):
    three_nvda(raw, con, summarize=0)
    cs.store_summary(con, {"call_file": "20261215T010000Z_NVDA.json", "slot": "NVDA", "given_ids": ["old"],
                           "cited_ids": ["old"], "summary": "old"})
    assert cs.current_summaries(con, "NVDA") == []


def test_summary_without_kept_articles_not_current(raw, con):
    raw("20261215T010000Z", "NVDA", [art("a1", "One")])
    raw("20261215T020000Z", "NVDA", [art("a1", "One")])  # all repeat_id: nothing kept
    load(con, raw)
    cs.store_summary(con, {"call_file": "20261215T020000Z_NVDA.json", "slot": "NVDA", "given_ids": [],
                           "cited_ids": ["a1"], "summary": "left over"})
    assert cs.current_summaries(con, "NVDA") == []


def test_uncited_summary_not_current(raw, con):
    three_nvda(raw, con, summarize=0)
    cs.store_summary(con, {"call_file": "20261215T010000Z_NVDA.json", "slot": "NVDA", "given_ids": ["a1"],
                           "cited_ids": [], "summary": "cut off"})
    assert cs.current_summaries(con, "NVDA") == []


def test_limit(raw, con):
    three_nvda(raw, con)
    cs.store_summary(con, cs.summarize_call(con, "20261215T030000Z_NVDA.json", StubClient([ok(["c1"])])))
    got = cs.current_summaries(con, "NVDA", limit=2)
    assert [s["call_file"][:16] for s in got] == ["20261215T030000Z", "20261215T020000Z"]


def test_coverage_counts(raw, con):
    three_nvda(raw, con, truncated_first=True)  # call 1 has 10 new articles -> possibly_truncated
    first = cs.summarize_call(con, "20261215T010000Z_NVDA.json", StubClient([ok(["a0", "a1"])]))
    cs.store_summary(con, first)
    got = cs.coverage(con, "NVDA")
    latest = con.execute("select fetched_at from api_calls where call_file = '20261215T020000Z_NVDA.json'").fetchone()[0]
    assert got == {"n_summaries": 2, "n_pending": 1, "n_sample": 1, "latest_poll": latest, "n_articles": 3}


def test_coverage_counts_calls_waiting_for_the_judge(raw, con):
    raw("20261215T010000Z", "NVDA", [art("a1", "One")])
    db.rebuild(con, raw.dir)  # no verdicts stored: the call waits for the judge
    assert cs.coverage(con, "NVDA")["n_pending"] == 1
