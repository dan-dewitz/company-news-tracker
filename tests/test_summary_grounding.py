"""Offline tests for evals/run_summary_grounding.py: sampling, the judge's input, the judge call and the scores."""

import duckdb
import pytest

from conftest import art
from test_call_summaries import StubClient, ok, load
from test_relevance import RaisingClient
from evals import run_summary_grounding as rsg
from evals.run_summary_grounding import judge_prompt, sample_summaries
from tracker import call_summaries as cs
from tracker import db


@pytest.fixture
def con(tmp_path, raw):
    c = db.connect(tmp_path / "news.duckdb")
    db.ensure_schema(c)
    for h in range(1, 6):
        raw(f"20261215T0{h}0000Z", "NVDA", [art(f"n{h}", f"Nvidia story {h}", desc=f"About Nvidia {h}")])
    raw("20261215T060000Z", "WELL", [art("w1", "Welltower buys homes")])
    load(c, raw)
    cs.summarize_pending(c, StubClient([ok("Nvidia did a thing.")]))
    return c


def files(items, slot):
    return {i["call_file"] for i in items if i["slot"] == slot}


def test_sample_is_stable(con):
    a = sample_summaries(con, per_slot=3, seed=0)
    assert files(a, "NVDA") == files(sample_summaries(con, per_slot=3, seed=0), "NVDA")
    assert files(sample_summaries(con, per_slot=3, seed=1), "NVDA") != files(a, "NVDA")


def test_sample_short_slot(con):
    got = sample_summaries(con, per_slot=3)
    assert len(files(got, "NVDA")) == 3 and len(files(got, "WELL")) == 1
    assert len(got) == 4


def test_sample_only_current(con):
    con.execute("update call_summaries set given_ids = ['old'] where call_file = '20261215T010000Z_NVDA.json'")
    got = sample_summaries(con, per_slot=10)
    assert "20261215T010000Z_NVDA.json" not in files(got, "NVDA")
    assert len(files(got, "NVDA")) == 4


def test_sample_slots_filter(con):
    assert {i["slot"] for i in sample_summaries(con, slots=["WELL"])} == {"WELL"}


def test_judge_prompt_has_summarizer_text(con):
    item = next(i for i in sample_summaries(con, slots=["NVDA"]))
    p = judge_prompt(item)
    assert cs._articles_block(item["articles"]) in p
    assert "<summary>\nNvidia did a thing.\n</summary>" in p
    assert "NVIDIA" in p.upper() and "(NVDA)" in p
    assert item["articles"][0]["description"].startswith("About Nvidia")


# ---- the judge call ---------------------------------------------------------

def claim(verdict="supported", ids=("n1",), other=False, text="Nvidia did a thing."):
    return {"claim": text, "reason": "r", "verdict": verdict, "article_ids": list(ids), "other_company": other}


@pytest.fixture
def item(con):
    return sample_summaries(con, slots=["NVDA"], per_slot=1)[0]


def test_judge_parses_claims(item):
    client = StubClient([({"claims": [claim(), claim("partial")]}, "end_turn")])
    got = rsg.judge_summary(item, client)
    assert got["error"] is None and [c["verdict"] for c in got["claims"]] == ["supported", "partial"]
    assert got["cost_usd"] == pytest.approx((1000 * rsg.PRICE_IN + 200 * rsg.PRICE_OUT) / 1e6)
    assert got["article_ids"] == [a["article_id"] for a in item["articles"]] and "articles" not in got
    call = client.calls[0]
    assert call["model"] == rsg.JUDGE_MODEL and call["messages"][0]["content"] == judge_prompt(item)


@pytest.mark.parametrize("client", [RaisingClient(), StubClient([({"claims": [claim()]}, "refusal")]),
                                    StubClient([("not json", "end_turn")])])
def test_judge_failure_recorded(item, client):
    got = rsg.judge_summary(item, client)
    assert got["error"] and got["claims"] == []


def test_judge_failure_names_exception(item):
    assert rsg.judge_summary(item, RaisingClient())["error"].startswith("RuntimeError")


def test_empty_claims_is_error(item):
    got = rsg.judge_summary(item, StubClient([({"claims": []}, "end_turn")]))
    assert got["error"] and got["claims"] == []


# ---- scores -----------------------------------------------------------------

def result(claims, error=None, ids=("n1",)):
    return {"call_file": "f", "slot": "NVDA", "summary": "s", "article_ids": list(ids), "claims": claims,
            "error": error, "cost_usd": 0.01}


def test_score_counts():
    good, bad, err = result([claim()]), result([claim("unsupported"), claim("partial")]), result([], "boom")
    s = rsg.score([good, bad, err])
    assert (s["graded"], s["fully_grounded"], s["unsupported"], s["partial"]) == (2, 1, 1, 1)
    assert s["errors"] == [err] and s["worst"][0] is bad
    assert s["cost_usd"] == pytest.approx(0.03)


def test_score_counts_other_company_and_bad_ids():
    s = rsg.score([result([claim(ids=("zz",)), claim(other=True)])])
    assert s["bad_ids"] == 1 and s["other_company"] == 1


# ---- command line -----------------------------------------------------------

def test_main_db_busy(tmp_path, monkeypatch, capsys):
    path = tmp_path / "news.duckdb"
    path.write_text("")
    def busy(*a, **k):
        raise duckdb.IOException("Could not set lock on file")
    monkeypatch.setattr(rsg.db, "connect", busy)
    assert rsg.main(["--db", str(path)]) == 1
    assert "The news database is busy (the pipeline is running). Try again in a minute." in capsys.readouterr().out


def test_main_no_summaries(tmp_path, capsys):
    path = tmp_path / "empty.duckdb"
    c = db.connect(path)
    db.ensure_schema(c)
    c.close()
    assert rsg.main(["--db", str(path)]) == 1
    assert "No current summaries to grade" in capsys.readouterr().out


def test_judge_prompt_has_poll_time(con):
    """The summarizer is told when the poll ran, so the judge must be too (a summary may repeat it)."""
    item = next(i for i in sample_summaries(con, slots=["WELL"]))
    assert "Polled at: 2026-12-15 06:00 UTC" in judge_prompt(item)


def test_main_missing_db(tmp_path, capsys):
    assert rsg.main(["--db", str(tmp_path / "nope.duckdb")]) == 1
    out = capsys.readouterr().out
    assert "No news database yet" in out and "busy" not in out
