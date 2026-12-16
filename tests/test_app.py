"""The answer page (app.py), driven with AppTest and a stubbed answer.ask: no Claude calls."""

from datetime import datetime, timezone
from unittest.mock import patch

import pytest
import streamlit as st
from streamlit.testing.v1 import AppTest

from conftest import ROOT
from tracker import answer

APP = str(ROOT / "app.py")
Q = "What has the news said about AMZN in the last 24 hours?"

RESULT = {
    "ticker": "AMZN", "company": "Amazon",
    "coverage": {"n_summaries": 16, "n_pending": 0, "n_sample": 8, "n_articles": 93,
                 "latest_poll": datetime(2026, 12, 16, 2, 36, tzinfo=timezone.utc)},
    "answer": {
        "overview": "Wells Fargo lifted its target from $326 to $360.",
        "themes": [{"title": "Nvidia payment terms", "summary": "A year to pay.", "tone": "mixed"}, {"title": "Chips [FT] deal", "summary": "More.", "tone": "neutral"}],
        "risks_catalysts": ["Risk: receivables"],
        "coverage_note": "Several polls were only a sample.",
    },
    "keynes": "In the long run we are all dead.",
    "prices": {"current": 253.28, "as_of": "2026-12-14",
               "windows": {"3m": {"change_pct": 2.0, "partial": False},
                           "1y": {"change_pct": 13.8, "partial": False},
                           "5y": {"change_pct": 50.0, "partial": True}}},
    "window": {"start": datetime(2026, 12, 15, 15, 56, tzinfo=timezone.utc),
               "end": datetime(2026, 12, 16, 15, 56, tzinfo=timezone.utc)},
    "message": None, "cost_usd": 0.0043,
}


@pytest.fixture(autouse=True)
def fresh_cache():
    st.cache_data.clear()
    yield
    st.cache_data.clear()


def asked(reply, question=Q):
    """Run the page, type the question and press Ask, with answer.ask returning `reply`."""
    side = reply if isinstance(reply, Exception) else None
    with patch.object(answer, "ask", return_value=None if side else reply, side_effect=side) as fake:
        at = AppTest.from_file(APP, default_timeout=10).run()
        at.text_input(key="question").set_value(question)
        at.form_submit_button[0].click().run()
    return at, fake


def text(at):
    return "\n".join(str(e.value) for kind in ("markdown", "caption", "header", "subheader", "info", "warning",
                                               "error") for e in getattr(at, kind))


def test_page_loads_without_asking():
    with patch.object(answer, "ask") as fake:
        at = AppTest.from_file(APP, default_timeout=10).run()
    assert not at.exception and fake.call_count == 0
    assert at.text_input(key="question") and at.pills(key="pick")


def test_pill_fills_in_question():
    with patch.object(answer, "ask") as fake:
        at = AppTest.from_file(APP, default_timeout=10).run()
        at.pills(key="pick").set_value("WMT").run()
    assert at.text_input(key="question").value == "What has the news said about WMT in the last 24 hours?" and fake.call_count == 0


def test_answer_is_shown():
    at, fake = asked([RESULT])
    page = text(at)
    assert not at.exception and fake.call_args.args[0] == Q
    assert "What the news said about Amazon in the last 24 hours" in page
    assert "News we collected Dec 15, 10:56 AM – Dec 16, 10:56 AM ET" in page
    assert "16 poll summaries" in page and "Nvidia payment terms" in page
    assert "example.com" not in page and "Risk: receivables" in page
    assert "What would Keynes say?" in page and "In the long run" in page and "0.0043" in page
    assert [m.value for m in at.metric][1:] == ["+2.0%", "+13.8%", "+50.0%"]
    assert "partial" in at.metric[3].label


def test_dollars_and_brackets_are_escaped():
    page = text(asked([RESULT])[0])
    assert r"\$326" in page and r"\$360" in page and r"\[FT\]" in page


def test_guard_refusal_is_info():
    at, _ = asked("I can only answer questions about the tracked companies.")
    assert at.info and "tracked companies" in at.info[0].value and not at.exception


def test_company_message_is_warning():
    at, _ = asked([dict(RESULT, answer=None, keynes=None, prices=None, message="No news summaries yet.")])
    assert at.warning and "No news summaries" in at.warning[0].value and not at.metric


def test_missing_prices_and_keynes():
    page = text(asked([dict(RESULT, prices=None, keynes=None)])[0])
    assert "Price data unavailable" in page and "No reading this time" in page


def test_unexpected_error_is_shown_not_raised():
    at, _ = asked(RuntimeError("no API key"))
    assert at.error and "no API key" in at.error[0].value and not at.exception


def test_empty_question_does_not_ask():
    at, fake = asked([RESULT], question="  ")
    assert fake.call_count == 0 and at.warning


def test_same_question_is_asked_once_and_answer_stays():
    with patch.object(answer, "ask", return_value=[RESULT]) as fake:
        at = AppTest.from_file(APP, default_timeout=10).run()
        at.text_input(key="question").set_value(Q)
        at.form_submit_button[0].click().run()
        at.form_submit_button[0].click().run()
        at.pills(key="pick").set_value("WMT").run()
    assert fake.call_count == 1 and "about Amazon in the last 24 hours" in text(at)
