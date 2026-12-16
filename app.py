"""Answer page: what has the news said about a tracked company in the last 24 hours (by collection time)?

    .venv/bin/streamlit run app.py

A front end for tracker.answer.ask(): the query guard, the company's call summaries in data/news.duckdb
(build them with `python -m tracker.pipeline`), Yahoo prices and a Keynes reading. Each question costs about
$0.003 and takes about 15 seconds, so the page asks only when Ask is pressed and reuses an answer for 10 minutes.
"""

import re

import streamlit as st

from tracker import answer
from tracker.query_guard import COMPANIES

TONE_COLOR = {"positive": "green", "negative": "red", "mixed": "orange", "neutral": "gray"}
WINDOWS = {"3m": "3 months", "1y": "1 year", "5y": "5 years"}


def md(text):
    """Escape model and article text for Markdown: `$` starts a LaTeX formula and brackets break links."""
    return re.sub(r"([\\$\[\]])", r"\\\1", str(text))


@st.cache_data(ttl=600, show_spinner=False)
def ask(question):
    return answer.ask(question)


def fill_question():
    if st.session_state.pick:
        st.session_state.question = f"What has the news said about {st.session_state.pick} in the last 24 hours?"


def show_prices(p):
    if not p:
        st.info("Price data unavailable: Yahoo couldn't be reached.")
        return
    with st.container(horizontal=True):
        st.metric(f"Price on {p['as_of']}", f"${p['current']:,.2f}", border=True)
        for key, name in WINDOWS.items():
            w = p["windows"][key]
            st.metric(name + (" (partial)" if w["partial"] else ""), f"{w['change_pct']:+.1f}%", border=True)


def show(result):
    st.header(md(answer.title_line(result)), divider="gray")
    if result.get("window"):
        st.caption(answer.window_line(result["window"]))
    if result["message"]:
        st.warning(result["message"])
        return
    a = result["answer"]
    st.caption(md(answer.coverage_line(result["coverage"])))
    st.markdown(md(a["overview"]))
    for theme in a["themes"]:
        with st.container(border=True):
            tone = theme["tone"]
            st.markdown(f"**{md(theme['title'])}** :{TONE_COLOR.get(tone, 'gray')}-badge[{md(tone)}]")
            st.markdown(md(theme["summary"]))
    if a["risks_catalysts"]:
        st.subheader("Risks and catalysts")
        st.markdown("\n".join(f"- {md(item)}" for item in a["risks_catalysts"]))
    st.caption(f"Coverage: {md(a['coverage_note'])}")
    show_prices(result["prices"])
    st.subheader("What would Keynes say?")
    if result["keynes"]:
        st.markdown(md(result["keynes"]))
    else:
        st.caption("No reading this time.")
    st.caption(f"Cost of this answer: \\${result['cost_usd']:.4f}")


st.set_page_config(page_title="Company news tracker")
st.title("What has the news said?")
st.caption("Answers come from summaries of the news collected for each company in the last 24 hours, "
           "with Yahoo prices.")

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
        st.session_state.error = None
        with st.spinner("Reading the news summaries and asking Claude (about 15 seconds)..."):
            try:
                st.session_state.out = ask(question)
            except Exception as exc:  # e.g. no API credentials: show it rather than a traceback
                st.session_state.out, st.session_state.error = None, str(exc)

if st.session_state.get("error"):
    st.error(f"Couldn't answer the question: {st.session_state.error}")
out = st.session_state.get("out")
if isinstance(out, str):
    st.info(out)
elif out:
    for result in out:
        show(result)
