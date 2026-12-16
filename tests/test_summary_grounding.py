"""Offline tests for evals/run_summary_grounding.py: sampling, the judge's input, the judge call and the scores."""

import pytest

from conftest import art
from test_call_summaries import StubClient, ok, load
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
