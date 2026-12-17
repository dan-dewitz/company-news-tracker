"""Answer page: what has the news said about a tracked company in the last 24 hours (by collection time)?

    .venv/bin/streamlit run app.py

A front end for tracker.answer.begin(): the query guard, then the company's call summaries in data/news.duckdb
(build them with `python -m tracker.pipeline`) go to two calls at once: a short story, shown as soon as it's back,
and a Keynes reading with Yahoo prices, shown when he's done. Each question costs about $0.003, so the page asks
only when Ask is pressed and reuses a finished answer for 10 minutes.
"""

import re
import time

import streamlit as st

from tracker import answer
from tracker.query_guard import COMPANIES

WINDOWS = {"3m": "3 months", "1y": "1 year", "5y": "5 years"}
REUSE_SECONDS = 600


def md(text):
    """Escape model and article text for Markdown: `$` starts a LaTeX formula and brackets break links."""
    return re.sub(r"([\\$\[\]])", r"\\\1", str(text))


@st.cache_resource
def finished_answers():
    """Finished answers by question, shared across sessions: {question: (time, str or list of result dicts)}."""
    return {}


def fill_question():
    if st.session_state.pick:
        st.session_state.question = f"What has the news said about {st.session_state.pick} in the last 24 hours?"


def reusable(out):
    """Whether a finished answer may be shown again: not one that tells the user to try again."""
    if isinstance(out, str):
        return out not in answer.TRANSIENT
    return not any(r["message"] in answer.TRANSIENT for r in out)


def remember(question, out):
    if reusable(out):
        finished_answers()[question] = (time.time(), out)


def show_prices(p):
    if not p:
        st.info("Price data unavailable: Yahoo couldn't be reached.")
        return
    with st.container(horizontal=True):
        st.metric(f"Price on {p['as_of']}", f"${p['current']:,.2f}", border=True)
        for key, name in WINDOWS.items():
            w = p["windows"][key]
            st.metric(name + (" (partial)" if w["partial"] else ""), f"{w['change_pct']:+.1f}%", border=True)


def show(p):
    """One company's answer, piece by piece: the story as soon as it's back, then prices, then Keynes."""
    result = p.result
    st.header(md(answer.title_line(result)), divider="gray")
    if result.get("window"):
        st.caption(answer.window_line(result["window"]))
    if result["message"] and result["message"] != answer.FAILED:  # FAILED is known only once both calls are back
        st.warning(result["message"])
        return
    st.caption(md(answer.coverage_line(result["coverage"])))
    with st.spinner("Reading the news..."):
        points = p.wait_story()
    if points:
        st.markdown("\n".join(f"- {md(point)}" for point in points))
    else:
        st.caption("No story this time.")
    show_prices(p.wait_prices())
    st.subheader("What would Keynes say?")
    with st.spinner("Keynes is thinking..."):
        reading = p.wait_keynes()
    if reading:
        st.markdown(md(reading))
    else:
        st.caption("No reading this time.")
    if not points and not reading:
        st.warning(answer.FAILED)
    st.caption(f"Cost of this answer: \\${p.finish()['cost_usd']:.4f}")


st.set_page_config(page_title="Company news tracker")
st.title("What has the news said?")
st.caption("A few key points from the news collected for each company in the last 24 hours, "
           "then what Keynes might make of it, with Yahoo prices.")

st.pills("Company", list(COMPANIES), key="pick", on_change=fill_question,
         format_func=lambda t: f"{COMPANIES[t]} ({t})")
with st.form("ask_form", border=False):
    st.text_input("Your question", key="question", placeholder="What has the news said about AMZN in the last 24 hours?")
    submitted = st.form_submit_button("Ask", type="primary", icon=":material/search:")

if submitted:
    question = st.session_state.question.strip()
    if not question:
        st.warning("Type a question or pick a company first.")
    else:
        st.session_state.error, st.session_state.out = None, None
        hit = finished_answers().get(question)
        inflight = st.session_state.get("inflight")
        if inflight and inflight[0] == question:
            pass  # already on its way: keep showing it rather than paying again
        elif hit and time.time() - hit[0] < REUSE_SECONDS:
            st.session_state.out, st.session_state.inflight = hit[1], None
        else:
            try:
                with st.spinner("Checking the question..."):
                    out = answer.begin(question)
            except Exception as exc:  # e.g. no API credentials: show it rather than a traceback
                st.session_state.error, st.session_state.inflight = str(exc), None
            else:
                if isinstance(out, str):
                    st.session_state.out, st.session_state.inflight = out, None
                    remember(question, out)
                else:
                    # Kept in session state so a click while Keynes is thinking picks the answer up again
                    st.session_state.inflight = (question, out)

if st.session_state.get("error"):
    st.error(f"Couldn't answer the question: {st.session_state.error}")
out = st.session_state.get("out")
inflight = st.session_state.get("inflight")
if inflight:
    question, pending = inflight
    for p in pending:
        show(p)  # waits only for what isn't back yet
    results = [p.finish() for p in pending]
    st.session_state.out = results
    del st.session_state["inflight"]
    remember(question, results)
elif isinstance(out, str):
    st.info(out)
elif out:
    for result in out:
        show(answer.Pending.ready(result))
