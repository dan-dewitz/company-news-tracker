import json
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest

from conftest import art
from tracker import answer, call_summaries as cs, db

GUARD_AMZN = {"label": "in_scope", "tickers": ["AMZN"], "reason": "asks about Amazon news"}
ANSWER = {"overview": "Amazon news was mixed.", "coverage_note": "Three polls.",
          "themes": [{"title": "Chips", "summary": "Nvidia terms.", "tone": "mixed"}],
          "risks_catalysts": ["AI spending"]}
PRICES = {"current": 220.0, "as_of": "2026-12-14", "windows": {
    w: {"start": 200.0, "change_pct": 10.0, "high": 230.0, "low": 190.0, "partial": False} for w in ("3m", "1y", "5y")}}


class Stub:
    """Queued replies: dict -> JSON text, str -> text, ("thinking",) -> only a thinking block,
    (reply, stop_reason) -> that reply with that stop reason."""

    def __init__(self, *replies):
        self.replies, self.calls = list(replies), []
        self.messages = self

    def create(self, **kwargs):
        self.calls.append(kwargs)
        reply = self.replies.pop(0)
        if isinstance(reply, Exception):
            raise reply
        stop = "end_turn"
        if isinstance(reply, tuple) and len(reply) == 2:
            reply, stop = reply
        if reply == ("thinking",):
            content = [SimpleNamespace(type="thinking", thinking="hmm")]
        else:
            text = reply if isinstance(reply, str) else json.dumps(reply)
            content = [SimpleNamespace(type="text", text=text)]
        return SimpleNamespace(stop_reason=stop, content=content,
                               usage=SimpleNamespace(input_tokens=1000, output_tokens=100))


def summarized_db(raw, tmp_path, polls):
    """A database where each poll (stamp, slot, article ids, summary text) is fetched and summarized."""
    for stamp, slot, ids, _ in polls:
        raw(stamp, slot, [art(i, f"Title {i}") for i in ids])
    p = tmp_path / "news.duckdb"
    con = db.connect(p)
    db.ensure_schema(con)
    db.rebuild(con, raw.dir)
    for stamp, slot, ids, text in polls:
        cf = f"{stamp}_{slot}.json"
        fetched = con.execute("select fetched_at from api_calls where call_file = ?", [cf]).fetchone()[0]
        cs.store_summary(con, {"call_file": cf, "slot": slot, "fetched_at": fetched, "given_ids": sorted(ids),
                               "n_returned": len(ids), "possibly_truncated": len(ids) == 10, "summary": text,
                               "summary_version": cs.SUMMARY_VERSION,
                               "pub_date_min": datetime(2026, 12, 15, tzinfo=timezone.utc),
                               "pub_date_max": datetime(2026, 12, 15, 1, tzinfo=timezone.utc)})
    con.close()
    return p


@pytest.fixture
def path(raw, tmp_path):
    """A database with 3 AMZN polls, each summarized, and 1 WMT poll summarized."""
    return summarized_db(raw, tmp_path, [
        ("20261215T010000Z", "AMZN", ["a1"], "Nvidia offered Amazon a year to pay."),
        ("20261215T020000Z", "AMZN", ["b1"], "AWS signed a Singapore deal."),
        ("20261215T030000Z", "AMZN", [f"c{i}" for i in range(10)], "Many deals."),
        ("20261215T040000Z", "WMT", ["w1"], "Walmart adds digital labels.")])


def run(stub, path, tmp_path, q="What has the news said about AMZN?", prices=lambda t: PRICES):
    return answer.ask(q, client=stub, db_path=path, log_path=tmp_path / "a.jsonl", get_prices=prices)


def call1_content(stub):
    return stub.calls[1]["messages"][0]["content"]




def test_question_is_wrapped_and_summaries_sent(path, tmp_path):
    stub = Stub(GUARD_AMZN, ANSWER, "Keynes.")
    run(stub, path, tmp_path)
    c = call1_content(stub)
    assert "<user_query>" in c and "<material>" in c and "Poll at" in c
    assert "Nvidia offered Amazon a year to pay." in c
    assert "Walmart" not in c


def test_sample_flag_reaches_the_prompt(path, tmp_path):
    stub = Stub(GUARD_AMZN, ANSWER, "Keynes.")
    run(stub, path, tmp_path)
    assert call1_content(stub).count("only a sample") == 1


def test_full_flow_and_log(path, tmp_path):
    out = run(Stub(GUARD_AMZN, ANSWER, "Keynes says hello."), path, tmp_path)
    r = out[0]
    assert r["keynes"] == "Keynes says hello." and r["answer"]["overview"] and r["message"] is None
    assert r["coverage"]["n_summaries"] == 3 and r["coverage"]["n_sample"] == 1
    line = json.loads((tmp_path / "a.jsonl").read_text().splitlines()[0])
    assert line["ticker"] == "AMZN" and line["n_summaries"] == 3 and line["truncated"] is False
    assert set(line["calls"]) == {"guard", "answer", "keynes"}
    assert set(line["calls"]["answer"]) == {"model", "input_tokens", "output_tokens", "cost_usd"}
    assert line["cost_usd"] == pytest.approx(3 * cs.cost_usd(1000, 100))


def test_keynes_prompt_gets_prices_not_raw_rows(path, tmp_path):
    stub = Stub(GUARD_AMZN, ANSWER, "Keynes.")
    run(stub, path, tmp_path)
    c = stub.calls[2]["messages"][0]["content"]
    assert "change_pct" in c and "Amazon news was mixed." in c
    assert stub.calls[2]["output_config"]["effort"] == "low"


def test_answer_call_uses_low_effort(path, tmp_path):
    stub = Stub(GUARD_AMZN, ANSWER, "Keynes.")
    run(stub, path, tmp_path)
    assert stub.calls[1]["output_config"]["effort"] == "low"
    assert stub.calls[1]["output_config"]["format"]["type"] == "json_schema"


def test_prices_unavailable_still_answers(path, tmp_path):
    stub = Stub(GUARD_AMZN, ANSWER, "Keynes.")
    out = run(stub, path, tmp_path, prices=lambda t: None)
    assert out[0]["keynes"] == "Keynes." and out[0]["prices"] is None
    assert "unavailable" in stub.calls[2]["messages"][0]["content"].lower()


def test_guard_rejection_returns_reply(path, tmp_path):
    stub = Stub({"label": "off_topic", "tickers": [], "reason": "weather"})
    out = run(stub, path, tmp_path, q="What's the weather?")
    assert isinstance(out, str) and len(stub.calls) == 1


def test_no_summaries_skips_claude(path, tmp_path):
    stub = Stub({"label": "in_scope", "tickers": ["NVDA"], "reason": "x"})
    out = run(stub, path, tmp_path, q="What has the news said about Nvidia?")
    assert "tracker.pipeline" in out[0]["message"] and out[0]["answer"] is None and out[0]["keynes"] is None
    assert len(stub.calls) == 1


def test_missing_db_gives_message(tmp_path):
    stub = Stub(GUARD_AMZN)
    out = run(stub, tmp_path / "nope.duckdb", tmp_path)
    assert out[0]["message"] and out[0]["answer"] is None and len(stub.calls) == 1


def test_answer_call_failure_skips_keynes(path, tmp_path):
    stub = Stub(GUARD_AMZN, "not json")
    out = run(stub, path, tmp_path)
    assert out[0]["message"] and out[0]["keynes"] is None and len(stub.calls) == 2


def test_answer_cut_off_counts_as_failure(path, tmp_path):
    stub = Stub(GUARD_AMZN, (ANSWER, "max_tokens"))
    out = run(stub, path, tmp_path)
    assert out[0]["message"] and out[0]["answer"] is None and len(stub.calls) == 2


def test_keynes_without_text_is_none(path, tmp_path):
    out = run(Stub(GUARD_AMZN, ANSWER, ("thinking",)), path, tmp_path)
    assert out[0]["keynes"] is None and out[0]["answer"]["overview"]


def test_two_tickers_answered_separately(path, tmp_path):
    stub = Stub({"label": "in_scope", "tickers": ["AMZN", "WMT"], "reason": "x"},
                ANSWER, "Keynes A.", dict(ANSWER, themes=[]), "Keynes W.")
    out = run(stub, path, tmp_path, q="Compare Amazon and Walmart")
    assert [r["ticker"] for r in out] == ["AMZN", "WMT"] and len(stub.calls) == 5


def test_caps_summaries_newest_first(path, tmp_path, monkeypatch):
    monkeypatch.setattr(answer, "MAX_SUMMARIES", 2)
    stub = Stub(GUARD_AMZN, ANSWER, "Keynes.")
    run(stub, path, tmp_path)
    c = call1_content(stub)
    assert "Many deals." in c and "AWS signed" in c and "Nvidia offered" not in c
    assert json.loads((tmp_path / "a.jsonl").read_text())["truncated"] is True




# ---- final review fixes -------------------------------------------------------

def test_keynes_api_error_keeps_answer_and_logs(path, tmp_path):
    out = run(Stub(GUARD_AMZN, ANSWER, RuntimeError("529 overloaded")), path, tmp_path)
    assert out[0]["answer"]["overview"] and out[0]["keynes"] is None
    line = json.loads((tmp_path / "a.jsonl").read_text().splitlines()[0])
    assert "answer" in line["calls"] and "keynes" not in line["calls"]


def test_answer_api_error_gives_message(path, tmp_path):
    stub = Stub(GUARD_AMZN, RuntimeError("timeout"))
    out = run(stub, path, tmp_path)
    assert out[0]["message"] and out[0]["answer"] is None and len(stub.calls) == 2
    assert (tmp_path / "a.jsonl").exists()


def test_guard_api_error_gives_message(path, tmp_path):
    out = run(Stub(RuntimeError("rate limited")), path, tmp_path)
    assert isinstance(out, str) and "try again" in out.lower()


def test_answer_missing_fields_is_failure(path, tmp_path):
    stub = Stub(GUARD_AMZN, {"overview": "Only an overview."})
    out = run(stub, path, tmp_path)
    assert out[0]["message"] and out[0]["answer"] is None and len(stub.calls) == 2


def test_keynes_call_gets_no_question(path, tmp_path):
    stub = Stub(GUARD_AMZN, ANSWER, "Keynes.")
    run(stub, path, tmp_path, q="What is the news on Amazon, and should I buy?")
    c = stub.calls[2]["messages"][0]["content"]
    assert "should I buy" not in c and "<user_query>" not in c


def test_keynes_prompt_rules_out_targets_and_advice():
    s = answer.KEYNES_SYSTEM.lower()
    assert "price target" in s and "holding cash" in s


# ---- 24-hour window, no citations ---------------------------------------------

UTC = timezone.utc


def test_no_citations_in_prompt_or_schema(path, tmp_path):
    assert "article_ids" not in str(answer.ANSWER_SCHEMA)
    assert "cite" not in answer.ANSWER_SYSTEM.lower() and "last 24 hours" in answer.ANSWER_SYSTEM
    stub = Stub(GUARD_AMZN, ANSWER, "Keynes.")
    out = run(stub, path, tmp_path)
    assert "a1 |" not in call1_content(stub) and "titles" not in out[0]


def test_only_polls_in_last_24_hours_are_sent(raw, tmp_path):
    p = summarized_db(raw, tmp_path, [
        ("20261213T120000Z", "AMZN", ["o1"], "Old news."),
        ("20261215T030000Z", "AMZN", ["c1"], "Many deals."),
        ("20261215T040000Z", "WMT", ["w1"], "Walmart adds digital labels.")])
    stub = Stub(GUARD_AMZN, ANSWER, "Keynes.")
    out = run(stub, p, tmp_path)
    c = call1_content(stub)
    assert "Old news." not in c and "Many deals." in c
    assert out[0]["window"] == {"start": datetime(2026, 12, 14, 4, tzinfo=UTC), "end": datetime(2026, 12, 15, 4, tzinfo=UTC)}
    assert out[0]["coverage"]["n_summaries"] == 1


def test_no_polls_in_window_gives_message(raw, tmp_path):
    p = summarized_db(raw, tmp_path, [
        ("20261213T120000Z", "AMZN", ["o1"], "Old news."),
        ("20261215T040000Z", "WMT", ["w1"], "Walmart adds digital labels.")])
    stub = Stub(GUARD_AMZN)
    out = run(stub, p, tmp_path)
    assert out[0]["message"] == "No news collected for Amazon in the last 24 hours."
    assert out[0]["answer"] is None and len(stub.calls) == 1


def test_window_line_format():
    w = {"start": datetime(2026, 12, 5, 14, 5, tzinfo=UTC), "end": datetime(2026, 12, 6, 14, 5, tzinfo=UTC)}
    assert answer.window_line(w) == "News we collected Dec 5, 9:05 AM – Dec 6, 9:05 AM ET"


def test_title_line():
    assert answer.title_line({"company": "Amazon"}) == "What the news said about Amazon in the last 24 hours"


def test_unsummarized_polls_in_window_say_so(raw, tmp_path):
    p = summarized_db(raw, tmp_path, [
        ("20261213T120000Z", "AMZN", ["o1"], "Old news."),
        ("20261215T040000Z", "WMT", ["w1"], "Walmart adds digital labels.")])
    raw("20261215T030000Z", "AMZN", [art("n1", "New, not summarized")])
    con = db.connect(p)
    db.rebuild(con, raw.dir)
    con.close()
    stub = Stub(GUARD_AMZN)
    out = run(stub, p, tmp_path)
    assert out[0]["message"] == ("1 poll collected for Amazon in the last 24 hours isn't summarized yet. "
                                 "Run `python -m tracker.pipeline` to summarize it.")
    assert len(stub.calls) == 1
