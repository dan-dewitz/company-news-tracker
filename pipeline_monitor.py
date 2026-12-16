"""Pipeline monitor: how each company's raw articles become the call summaries in DuckDB.

    .venv/bin/streamlit run pipeline_monitor.py

Reads data/news.duckdb read-only. Build or refresh it with `.venv/bin/python -m tracker.pipeline`
(close this page first: DuckDB allows one writer or several readers).
"""

from datetime import datetime, timezone
from zoneinfo import ZoneInfo

import streamlit as st

from tracker import pipeline_view
from tracker.query_guard import COMPANIES

ET = ZoneInfo("America/New_York")  # all times on this page are US Eastern, as in monitor.py
TIME_FMT = "%b %d %I:%M %p"
STAGES = [  # (column, label shown on the chart)
    ("duplicate_flag", "NewsData duplicate flag"),
    ("repeat_id", "Repeat (same id)"),
    ("repeat_title", "Repeat (same title)"),
    ("off_topic", "Off-topic (judge)"),
    ("kept", "Kept: first seen, not rejected"),
]
REJECT_LABELS = {  # the judge's rejection categories, as shown on this page
    "name_clash": "Name clash",
    "location_only": "Location only",
    "shopping_deal": "Shopping deal",
    "list_mention": "List mention",
}


def et(ts):
    return ts.astimezone(ET).strftime(TIME_FMT) if ts is not None and ts == ts else "—"


def call_time(call_file):
    try:
        return et(datetime.strptime(call_file[:16], "%Y%m%dT%H%M%SZ").replace(tzinfo=timezone.utc))
    except ValueError:
        return call_file


st.set_page_config(page_title="Pipeline monitor", layout="wide")

with st.container(horizontal=True, vertical_alignment="center"):
    st.title("Pipeline: raw articles to summaries", anchor=False)
    st.button("Refresh", icon=":material/refresh:", type="tertiary")

funnel = pipeline_view.load_funnel()
if funnel is None:
    st.info("Run `.venv/bin/python -m tracker.pipeline` to build `data/news.duckdb`, then refresh. "
            "If the pipeline is running now, wait for it to finish.",
            title="No database to read yet, or the pipeline is running")
    st.stop()

mtime = pipeline_view.last_run()
st.caption(f"Database last written {et(datetime.fromtimestamp(mtime, timezone.utc)) if mtime else '—'} ET. "
           "Dedup is per company: an article is kept in the first call that returned it for that company.")

# ---- totals -----------------------------------------------------------------
totals = funnel.sum(numeric_only=True)
with st.container(horizontal=True):
    st.metric("Articles returned", f"{int(totals.returned):,}", border=True)
    st.metric("Kept", f"{int(totals.kept):,}", border=True,
              help="Unique per company after the id and title checks, and not rejected by the relevance judge")
    st.metric("Removed as repeats", f"{int(totals.returned - totals.kept - totals.off_topic):,}", border=True)
    st.metric("Removed as off-topic", f"{int(totals.off_topic):,}", border=True,
              help=f"{int(totals.unjudged):,} kept articles still wait for the judge")
    st.metric("Judge cost", f"${totals.judge_cost_usd:.4f}", border=True)
    st.metric("Calls summarized", f"{int(totals.calls_summarized)} of {int(totals.calls_with_kept)}", border=True,
              help="Calls with at least one kept article that have a current Haiku summary")
    st.metric("Summary cost", f"${totals.cost_usd:.4f}", border=True)

# ---- funnel per company -----------------------------------------------------
with st.container(border=True):
    st.subheader("Funnel per company", anchor=False)
    st.caption("Each bar is every article the company's calls returned, split by what happened to it: the dedup "
               "removes repeats, then a Haiku judge removes articles that aren't news about the company. Articles "
               "the judge hasn't seen yet count as kept, and their calls wait to be summarized.")
    chart_df = funnel[["slot"] + [c for c, _ in STAGES]].sort_values("slot", ascending=False)
    st.echarts_chart(
        {
            "tooltip": {"trigger": "axis", "axisPointer": {"type": "shadow"}},
            "legend": {"top": 0},
            "grid": {"left": 60, "right": 20, "top": 40, "bottom": 20},
            "dataset": {"source": chart_df},
            "xAxis": {"type": "value", "name": "articles"},
            "yAxis": {"type": "category"},
            "series": [{"type": "bar", "stack": "all", "name": label, "encode": {"x": col, "y": "slot"}}
                       for col, label in STAGES],
        },
        height=420,
        alt="Articles each company's calls returned, split into kept, removed as repeats and removed as off-topic",
    )
    table = funnel.rename(columns={
        "slot": "Company", "returned": "Returned", "duplicate_flag": "Dup flag", "repeat_id": "Repeat id",
        "repeat_title": "Repeat title", "off_topic": "Off-topic", "kept": "Kept", "unjudged": "Unjudged",
        "not_judged": "Not judged (kept)", "calls_with_kept": "Calls with news", "calls_summarized": "Summarized",
        "calls_pending": "Not yet summarized", "judge_cost_usd": "Judge cost ($)", "cost_usd": "Summary cost ($)"})
    st.dataframe(table, hide_index=True,
                 column_config={
                     "Judge cost ($)": st.column_config.NumberColumn(format="%.4f"),
                     "Summary cost ($)": st.column_config.NumberColumn(format="%.4f"),
                     "Not judged (kept)": st.column_config.NumberColumn(
                         help="The judge refused or failed twice, so the article was kept unjudged"),
                 },
                 alt="Per-company counts for each dedup and relevance step and summary coverage")

# ---- title-based drops ------------------------------------------------------
drops = pipeline_view.load_title_drops()
with st.container(border=True):
    st.subheader(f"Removed by title match ({0 if drops is None else len(drops)})", anchor=False)
    st.caption("Same normalized title as an article the company already kept, but a different id. "
               "Check these: two different stories with the same headline would show up here.")
    if drops is not None and not drops.empty:
        drops = drops.assign(dropped_call=drops.dropped_call.map(call_time),
                             matched_call=drops.matched_call.map(call_time))
        st.dataframe(drops.rename(columns={
            "slot": "Company", "dropped_title": "Removed title", "matched_title": "Kept title",
            "dropped_source": "Removed source", "matched_source": "Kept source",
            "dropped_call": "Removed from call (ET)", "matched_call": "Kept in call (ET)"}),
            hide_index=True, alt="Articles removed because their title matched one already kept")

# ---- relevance rejects --------------------------------------------------------
rejected = pipeline_view.load_rejected()
with st.container(border=True):
    st.subheader(f"Rejected as off-topic ({0 if rejected is None else len(rejected)})", anchor=False)
    st.caption("Articles the relevance judge decided aren't news about the company. Check these: the rule is "
               "\"when unsure, keep it\", so real news here is a judge mistake.")
    if rejected is not None and not rejected.empty:
        with st.container(horizontal=True, vertical_alignment="bottom"):
            company = st.selectbox("Company", ["All companies", *sorted(rejected.slot.unique())],
                                   key="rejected_company")
            categories = st.pills("Reason", list(REJECT_LABELS), format_func=REJECT_LABELS.get,
                                  selection_mode="multi", default=list(REJECT_LABELS), key="rejected_categories")
        shown = rejected[rejected.category.isin(categories)]
        if company != "All companies":
            shown = shown[shown.slot == company]
        shown = shown.assign(call_file=shown.call_file.map(call_time),
                             category=shown.category.map(lambda c: REJECT_LABELS.get(c, c)))
        st.dataframe(
            shown.rename(columns={"slot": "Company", "title": "Title", "source_name": "Source",
                                  "category": "Reason", "reason": "Judge's explanation", "call_file": "Call (ET)"}),
            hide_index=True, alt="Articles the relevance judge rejected, with its reason for each")

# ---- summaries for one company -----------------------------------------------
with st.container(border=True):
    st.subheader("Call summaries", anchor=False)
    slots = funnel.slot.tolist()
    slot = st.selectbox("Company", slots, format_func=lambda s: f"{COMPANIES.get(s, s)} ({s})", key="slot")
    summaries = pipeline_view.load_summaries(slot=slot)
    if summaries is None or summaries.empty:
        st.caption("No summaries for this company yet.")
    else:
        shown = summaries.assign(
            called=summaries.fetched_at.map(et),
            published=[f"{et(a)} – {et(b)}" for a, b in zip(summaries.pub_date_min, summaries.pub_date_max)],
            sample=summaries.possibly_truncated.map(lambda t: "Yes: all 10 new, may have missed some" if t else "No"),
        )[["called", "published", "n_articles", "n_cited", "sample", "summary", "cost_usd"]]
        st.dataframe(
            shown, hide_index=True, row_height=120,
            column_config={
                "called": "Call (ET)", "published": "Published (ET)", "n_articles": "Articles",
                "n_cited": "Cited", "sample": "Coverage is a sample?",
                "summary": st.column_config.TextColumn("Summary", width="large"),
                "cost_usd": st.column_config.NumberColumn("Cost ($)", format="%.5f"),
            },
            alt=f"Haiku summaries of each {slot} call, newest first",
        )
