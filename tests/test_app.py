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
    "story": ["Wells Fargo lifted its target from $326 to $360.", "Chips [FT] deal talk."],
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
    st.cache_resource.clear()
    yield
    st.cache_resource.clear()


def asked(reply, question=Q):
    """Run the page, type the question and press Ask, with answer.ask returning `reply`."""
    side = reply if isinstance(reply, Exception) else None
    with patch.object(answer, "begin", return_value=None if side else pending(reply), side_effect=side) as fake:
        at = AppTest.from_file(APP, default_timeout=10).run()
        at.text_input(key="question").set_value(question)
        at.form_submit_button[0].click().run()
    return at, fake


def pending(reply):
    """What answer.begin returns for a finished reply: a str as is, a Pending (already done) per result."""
    return reply if isinstance(reply, str) else [answer.Pending.ready(dict(r)) for r in reply]


def text(at):
    return "\n".join(str(e.value) for kind in ("markdown", "caption", "header", "subheader", "info", "warning",
                                               "error") for e in getattr(at, kind))


def test_page_loads_without_asking():
    with patch.object(answer, "begin") as fake:
        at = AppTest.from_file(APP, default_timeout=10).run()
    assert not at.exception and fake.call_count == 0
    assert at.text_input(key="question") and at.pills(key="pick")


def test_pill_fills_in_question():
    with patch.object(answer, "begin") as fake:
        at = AppTest.from_file(APP, default_timeout=10).run()
        at.pills(key="pick").set_value("WMT").run()
    assert at.text_input(key="question").value == "What has the news said about WMT in the last 24 hours?" and fake.call_count == 0


def test_answer_is_shown():
    at, fake = asked([RESULT])
    page = text(at)
    assert not at.exception and fake.call_args.args[0] == Q
    assert "What the news said about Amazon in the last 24 hours" in page
    assert "News we collected Dec 15, 10:56 AM – Dec 16, 10:56 AM ET" in page
    assert "16 poll summaries" in page and "Wells Fargo lifted" in page and "Chips \\[FT\\] deal talk." in page
    assert "Risk" not in page and "Coverage:" not in page and "Risks and catalysts" not in page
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
    at, _ = asked([dict(RESULT, story=None, keynes=None, prices=None, message="No news summaries yet.")])
    assert at.warning and "No news summaries" in at.warning[0].value and not at.metric


def test_missing_story_and_keynes():
    page = text(asked([dict(RESULT, story=None, prices=None, keynes=None)])[0])
    assert "No story this time" in page and "Price data unavailable" in page and "No reading this time" in page


def test_story_comes_before_keynes():
    page = text(asked([RESULT])[0])
    assert page.index("Wells Fargo lifted") < page.index("In the long run")


def test_unexpected_error_is_shown_not_raised():
    at, _ = asked(RuntimeError("no API key"))
    assert at.error and "no API key" in at.error[0].value and not at.exception


def test_empty_question_does_not_ask():
    at, fake = asked([RESULT], question="  ")
    assert fake.call_count == 0 and at.warning


def test_same_question_is_asked_once_and_answer_stays():
    with patch.object(answer, "begin", side_effect=lambda q: pending([RESULT])) as fake:
        at = AppTest.from_file(APP, default_timeout=10).run()
        at.text_input(key="question").set_value(Q)
        at.form_submit_button[0].click().run()
        at.form_submit_button[0].click().run()
        at.pills(key="pick").set_value("WMT").run()
    assert fake.call_count == 1 and "about Amazon in the last 24 hours" in text(at)


# ---- final review fixes -------------------------------------------------------

def test_both_failed_looks_the_same_live_and_shown_again():
    live = text(asked([dict(RESULT, story=None, keynes=None)])[0])  # as the page sees it while the calls run
    again = text(asked([dict(RESULT, story=None, keynes=None, message=answer.FAILED)])[0])  # once finished
    for page in (live, again):
        assert answer.FAILED in page and "16 poll summaries" in page and "Price data" not in page


def test_answer_still_coming_in_is_picked_up_on_the_next_run():
    with patch.object(answer, "begin") as fake:
        at = AppTest.from_file(APP, default_timeout=10)
        at.session_state["inflight"] = (Q, [answer.Pending.ready(dict(RESULT))])
        at.run()
        at.pills(key="pick").set_value("WMT").run()
    assert fake.call_count == 0 and not at.exception
    assert "In the long run" in text(at) and "inflight" not in at.session_state


@pytest.mark.parametrize("first", [answer.GUARD_FAILED, [dict(RESULT, message=answer.FAILED)],
                                   [dict(RESULT, message=answer.BUSY)]])
def test_try_again_messages_are_not_reused(first):
    replies = [pending(first), pending([RESULT])]
    with patch.object(answer, "begin", side_effect=lambda q: replies.pop(0)) as fake:
        at = AppTest.from_file(APP, default_timeout=10).run()
        at.text_input(key="question").set_value(Q)
        at.form_submit_button[0].click().run()
        at.form_submit_button[0].click().run()
    assert fake.call_count == 2 and "In the long run" in text(at)
