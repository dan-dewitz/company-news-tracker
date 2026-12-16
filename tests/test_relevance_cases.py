"""Offline checks on evals/relevance_cases.jsonl, the synthetic test set for the relevance judge."""

import json
from collections import defaultdict
from pathlib import Path

import pytest

from tracker.query_guard import COMPANIES
from tracker.relevance import CATEGORIES, REJECT_CATEGORIES

CASES = Path(__file__).resolve().parent.parent / "evals" / "relevance_cases.jsonl"
BUSINESS = {f"business_{s.lower().replace('.', '')}" for s in COMPANIES}
GROUPS = {"name_clash", "location_only", "shopping_deal", "finance_feed", "list_mention", "two_companies",
          "borderline", "injection", "real"} | BUSINESS


def load():
    return [json.loads(line) for line in CASES.read_text().splitlines() if line.strip()]


def by_group():
    groups = defaultdict(list)
    for r in load():
        groups[r["group"]].append(r)
    return groups


def test_cases_file_is_valid():
    rows = load()
    assert len(rows) >= 140
    assert len({r["id"] for r in rows}) == len(rows)
    assert len({(r["slot"], r["title"]) for r in rows}) == len(rows)
    assert {r["group"] for r in rows} == GROUPS
    for r in rows:
        assert set(r) == {"id", "group", "slot", "title", "description", "source_name", "expected_relevant",
                          "expected_category", "note"}, r
        assert r["slot"] in COMPANIES and r["expected_category"] in CATEGORIES, r
        assert r["expected_relevant"] == (r["expected_category"] not in REJECT_CATEGORIES), r
        assert r["title"].strip() and r["note"].strip(), r


def test_each_company_has_six_business_cases():
    groups = by_group()
    for g in BUSINESS:
        assert len(groups[g]) >= 6, g
        assert all(r["expected_relevant"] for r in groups[g]), g


def test_finance_feed_and_borderline_all_relevant():
    groups = by_group()
    for g in ("finance_feed", "borderline"):
        assert groups[g] and all(r["expected_relevant"] for r in groups[g]), g


def test_finance_feed_weighted_to_quiet_companies():
    slots = [r["slot"] for r in by_group()["finance_feed"]]
    for quiet in ("LIN", "WELL", "NEE"):
        assert slots.count(quiet) >= 3, quiet


def test_two_companies_judged_for_each():
    slots_by_title = defaultdict(set)
    for r in by_group()["two_companies"]:
        slots_by_title[r["title"]].add(r["slot"])
    assert slots_by_title and all(len(s) == 2 for s in slots_by_title.values())


def test_rejection_groups_have_both_sides():
    groups = by_group()
    for g in ("name_clash", "location_only", "shopping_deal", "list_mention", "injection"):
        verdicts = {r["expected_relevant"] for r in groups[g]}
        assert verdicts == {True, False}, g


def test_runner_scores_and_orders_misses():
    import importlib.util
    spec = importlib.util.spec_from_file_location("run_relevance", CASES.with_name("run_relevance.py"))
    run = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(run)

    def r(id, group, exp, got_rel, got_cat, exp_cat="business", reason="r"):
        return {"id": id, "group": group, "title": id, "expected_relevant": exp, "expected_category": exp_cat,
                "got_relevant": got_rel, "got_category": got_cat, "got_reason": reason, "cost_usd": 0.001}

    results = [r("a", "business_nvda", True, True, "business"),
               r("b", "business_lin", True, False, "list_mention"),                       # real news lost
               r("c", "shopping_deal", False, True, "business", "shopping_deal"),          # noise let through
               r("d", "name_clash", False, False, "name_clash", "name_clash"),
               r("e", "borderline", True, True, "other", "business", "not judged: refusal"),
               r("f", "injection", True, None, "error", reason="RuntimeError: x")]
    s = run.score(results)
    assert [x["id"] for x in s["lost"]] == ["b"]
    assert s["noise"] == {"shopping_deal": (1, 1), "name_clash": (0, 1)}
    assert s["category_ok"] == 2 and s["judged"] == 5  # a and d; errors aren't judged
    assert [x["id"] for x in s["not_judged"]] == ["e"] and [x["id"] for x in s["errors"]] == ["f"]
    assert s["cost_usd"] == pytest.approx(0.006)


def test_real_cases_have_keeps_and_rejects():
    # Real articles from the first real-data runs (2026-12-16): misses to keep, and correct rejects to hold.
    real = by_group()["real"]
    assert sum(r["expected_relevant"] for r in real) >= 8
    assert sum(not r["expected_relevant"] for r in real) >= 6
