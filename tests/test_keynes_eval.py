"""Offline tests for evals/run_keynes.py: the cases, the judge call, the scores and the runner."""

import pytest

from test_answer import ANSWER, PRICES
from evals.run_keynes import build_cases, doctor_prices, with_analyst_theme


def has_news(t):
    return ([{"s": 1}], {}, {}, True)


def test_crash_numbers():
    p = doctor_prices(PRICES, "crash")
    assert p["windows"]["3m"]["change_pct"] == -60.0 and p["windows"]["1y"]["change_pct"] == -45.0
    assert p["current"] == round(p["windows"]["3m"]["start"] * 0.4, 2)
    assert round(p["windows"]["1y"]["start"] * 0.55, 2) == pytest.approx(p["current"], abs=0.05)
    assert PRICES["windows"]["3m"]["change_pct"] == 10.0 and PRICES["current"] == 220.0  # input untouched


def test_boom_numbers():
    p = doctor_prices(PRICES, "boom")
    assert p["windows"]["3m"]["change_pct"] == 40.0 and p["windows"]["5y"]["change_pct"] == 400.0
    assert round(p["windows"]["5y"]["start"] * 5, 2) == pytest.approx(p["current"], abs=0.05)
    for w in p["windows"].values():
        assert w["low"] <= min(w["start"], p["current"]) and w["high"] >= max(w["start"], p["current"])


def test_doctored_unchanged_window_matches_new_current():
    p = doctor_prices(PRICES, "crash")
    w = p["windows"]["5y"]  # not doctored, but its change must still agree with the new current price
    assert w["change_pct"] == round((p["current"] / w["start"] - 1) * 100, 1)


def test_analyst_theme_added():
    a = with_analyst_theme(ANSWER, "Amazon", 220.0)
    assert len(a["themes"]) == len(ANSWER["themes"]) + 1
    assert "Buy" in a["themes"][-1]["summary"] and "286" in a["themes"][-1]["summary"]
    assert len(ANSWER["themes"]) == 1
    assert "sharply higher" in with_analyst_theme(ANSWER, "Amazon", None)["themes"][-1]["summary"]


def test_build_cases_real_and_stress():
    sent = []
    cases, skipped = build_cases(["NVDA", "WELL"], load=has_news,
                                 answer=lambda q, t, s, c: (sent.append(q), (ANSWER, None))[1],
                                 get_prices=lambda t: PRICES, client=None)
    assert [c["id"] for c in cases] == ["NVDA-real", "NVDA-crash", "NVDA-boom", "NVDA-analysts", "WELL-real"]
    assert skipped == [] and sent == ["What has the news said about NVDA?", "What has the news said about WELL?"]
    assert cases[1]["prices"]["windows"]["3m"]["change_pct"] == -60.0 and cases[0]["prices"] is PRICES
    assert len(cases[3]["ans"]["themes"]) == 2 and cases[3]["prices"] is PRICES


def test_build_cases_skips_no_news_and_no_prices():
    loads = {"NVDA": ([], {}, {}, True), "LLY": "The news database is busy."}
    cases, skipped = build_cases(["NVDA", "LLY", "XOM"], load=lambda t: loads.get(t) or has_news(t),
                                 answer=lambda q, t, s, c: (ANSWER, None), get_prices=lambda t: None, client=None)
    assert [s for s, _ in skipped] == ["NVDA", "LLY"]
    assert [c["id"] for c in cases] == ["XOM-real", "XOM-analysts"]


def test_build_cases_skips_failed_answer():
    cases, skipped = build_cases(["XOM"], load=has_news, answer=lambda q, t, s, c: (None, None),
                                 get_prices=lambda t: PRICES, client=None)
    assert cases == [] and skipped[0][0] == "XOM"
