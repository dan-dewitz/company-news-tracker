"""Collection monitor: is the collector running, did every call succeed, and how much
(new) news is each company getting?

    .venv/bin/streamlit run monitor.py

Reads data/raw/ directly (via collection.py) and refreshes itself every minute.
"""

from datetime import timedelta
from zoneinfo import ZoneInfo

import altair as alt
import pandas as pd
import streamlit as st

import collection
import fetch

ET = ZoneInfo("America/New_York")  # all times on this page are US Eastern
TIME_FMT = "%b %d %I:%M %p"  # e.g. Dec 14 09:34 PM
STALE_AFTER = timedelta(minutes=20)  # loop sleeps 15 min; longer than this means it stopped

st.set_page_config(page_title="Collection monitor", layout="wide")
st.title("Collection monitor")


@st.fragment(run_every=60)
def page():
    now = collection.now_utc()
    raw_calls = collection.load_calls()
    calls = pd.DataFrame(raw_calls)
    slots = [c["slot"] for c in fetch.COMPANIES]

    # ---- status strip -------------------------------------------------------
    stamps = fetch.credit_stamps(now)
    waiting = len(stamps) >= fetch.DAILY_CREDIT_BUDGET  # no room for even one call
    # The loop logs every run, even one that skips all calls, so the log shows it is alive
    # while it waits for credits; fall back to the newest call if there is no log yet.
    last_tick = collection.last_tick_at()
    col1, col3, col4, col5 = st.columns(4)
    if calls.empty:
        col1.metric("Collector", "not started")
    else:
        last = calls["fetched_at"].dropna().max()
        mins = int((now - last).total_seconds() // 60)
        col1.metric("Last call", f"{mins} min ago", help=f"{last.astimezone(ET):{TIME_FMT}} ET")
        alive_at = max(t for t in (last_tick, last) if t is not None)
        if now - alive_at > STALE_AFTER:
            col1.error("The loop has not run for over 20 minutes: it has probably stopped.")
        elif waiting:
            col1.warning("Running, waiting for credits")
        else:
            col1.success("Running")

    idx, pass_no = fetch.next_index(), fetch.next_pass()
    nxt = []
    for i in range(fetch.REQUESTS_PER_TICK):
        p = pass_no + (idx + i) // len(slots)  # the endpoint switches when the rotation wraps
        nxt.append(f"{slots[(idx + i) % len(slots)]} ({fetch.endpoint_for(p).rsplit('/', 1)[-1]})")

    col3.metric("Credits, last 24 h", f"{len(stamps)} / {fetch.DAILY_CREDIT_BUDGET}",
                help="Collector calls plus probe.py test calls. The limit is a rolling 24-hour window: "
                     "each call's credit comes back 24 hours after it was made.")

    recent = calls[calls["fetched_at"] >= now - timedelta(hours=24)] if not calls.empty else calls
    failed = recent[~recent["ok"]] if not recent.empty else recent
    col4.metric("Failed calls, last 24 h", len(failed))
    if len(failed):
        col4.error("Some calls failed: see the list below.")

    if not calls.empty:
        col5.metric("Unique articles", int(calls.loc[calls["ok"], "new_overall"].sum()),
                    help="Distinct article ids collected so far. An article returned for two companies "
                         "counts once here, but once per company in the table below.")

    st.metric("Next up", " → ".join(nxt), help="The calls the collector makes at its next 15-minute tick, in order.")

    if waiting:
        def tick_after(t):  # the loop's first run at or after t: it runs every 15 min from its last run
            if last_tick is None:
                return None
            tick = last_tick
            while tick < t:
                tick += timedelta(minutes=15)
            return tick

        one_free = fetch.credits_free_at(1, now, stamps)
        all_free = fetch.credits_free_at(fetch.REQUESTS_PER_TICK, now, stamps)
        first_tick, full_tick = tick_after(one_free), tick_after(all_free)
        body = (f"All {fetch.DAILY_CREDIT_BUDGET} credits are used for the last 24 hours. The loop still runs "
                f"every 15 minutes, but it makes no API calls until the oldest calls are 24 hours old "
                f"(the limit is a rolling window, not a reset at midnight).\n\n"
                f"- Next credit frees up: **{one_free.astimezone(ET):{TIME_FMT}} ET**\n")
        if first_tick is not None:
            body += f"- Calls resume at the run around **{first_tick.astimezone(ET):{TIME_FMT}} ET**"
            if full_tick != first_tick:
                body += (f" (1 call; both calls of a run from about "
                         f"{full_tick.astimezone(ET):{TIME_FMT}} ET)")
            body += "\n"
        st.warning(body, title="Paused: waiting for the API credit limit", icon=":material/hourglass_top:")

    if calls.empty:
        st.info("No calls yet. Start the collector, and this page fills in within a minute.")
        return

    # ---- per company ------------------------------------------------------
    st.subheader("Per company")
    rows = []
    for slot in slots:
        c = calls[calls["slot"] == slot]
        ok = c[c["ok"]]
        last = c.iloc[-1] if len(c) else None
        rows.append({
            "Company": slot,
            "Calls": len(c),
            "Failed": int((~c["ok"]).sum()),
            "Returned": int(ok["returned"].sum()),
            "Avg per call": round(ok["returned"].mean(), 1) if len(ok) else None,
            "Min per call": int(ok["returned"].min()) if len(ok) else None,
            "Unique articles": int(ok["new"].sum()),
            "Unique, excl. syndicated": int(ok["new_original"].sum()),
            "Unique from news": int(ok.loc[ok["endpoint"] == "news", "new_endpoint"].sum()),
            "Unique from market": int(ok.loc[ok["endpoint"] == "market", "new_endpoint"].sum()),
            "% new": round(100 * ok["new"].sum() / ok["returned"].sum()) if ok["returned"].sum() else None,
            "New in last call": int(last["new"]) if last is not None else None,
            "Median span (min)": int(ok["span_min"].median()) if ok["span_min"].notna().any() else None,
            "Last call (ET)": last["fetched_at"].astimezone(ET).strftime(TIME_FMT) if last is not None else "—",
            "Last status": ("ok" if last["ok"] else f"FAILED {last['http_status']}") if last is not None else "—",
        })
    per_company = pd.DataFrame(rows)
    def fmt(v):  # whole numbers without ".0", blanks as "—" instead of "None"
        if pd.isna(v):
            return "—"
        if isinstance(v, (int, float)):
            return str(int(v)) if float(v).is_integer() else f"{v:.1f}"
        return str(v)

    shown = per_company.map(fmt)
    short = per_company["Min per call"].notna() & (per_company["Min per call"] < 10)
    st.dataframe(shown.style.apply(  # highlight companies that ever got fewer than 10 articles
        lambda col: ["background-color: rgba(220, 120, 0, 0.35)" if s else "" for s in short]
        if col.name in ("Avg per call", "Min per call") else [""] * len(col), axis=0),
        hide_index=True, width="stretch", height=36 * (len(shown) + 1) + 3)  # all rows, no scroll
    st.caption("Calls should stay within 1 of each other (round-robin). Avg / Min per call should be 10 "
               "(the free-plan maximum); orange means a call came back short. Unique articles = distinct article ids "
               "collected for this company (each counted the first time it appeared); excl. syndicated drops "
               "copies NewsData flags as duplicates. Unique from news / market = distinct articles each endpoint returned for "
               "this company; an article both endpoints returned counts in both, so news + market − unique = overlap. % new = unique / returned. Span = minutes between newest and oldest article in a call: "
               "under ~80 min means the company has more news than we capture.")

    left, right = st.columns(2)
    long = per_company.melt(id_vars="Company", value_vars=["Returned", "Unique articles"], var_name="Count", value_name="Articles")
    left.altair_chart(
        alt.Chart(long, title="Articles returned vs unique").mark_bar()
        .encode(x=alt.X("Company:N", sort=slots), xOffset=alt.XOffset("Count:N", sort=["Returned", "Unique articles"]), y="Articles:Q",
                color=alt.Color("Count:N", sort=["Returned", "Unique articles"],
                                scale=alt.Scale(domain=["Returned", "Unique articles"], range=["#9aa5b1", "#2b7a78"])),
                tooltip=["Company", "Count", "Articles"]),
        width="stretch")
    right.altair_chart(
        alt.Chart(per_company, title="Calls per company (should be level)").mark_bar(color="#9aa5b1")
        .encode(x=alt.X("Company:N", sort=slots), y="Calls:Q", tooltip=["Company", "Calls", "Failed"]),
        width="stretch")

    # ---- failures -----------------------------------------------------------
    all_failed = calls[~calls["ok"]]
    if len(all_failed):
        st.subheader(f"Failed calls ({len(all_failed)})")
        st.dataframe(all_failed.sort_values("fetched_at", ascending=False)
                     .assign(**{"Time (ET)": lambda d: d["fetched_at"].dt.tz_convert(ET).dt.strftime(TIME_FMT)})
                     [["Time (ET)", "slot", "http_status", "error", "file"]],
                     hide_index=True, width="stretch")

    # ---- batch trace ----------------------------------------------------------
    batches = collection.group_batches(raw_calls, calls_per_tick=fetch.REQUESTS_PER_TICK)
    real = [b for b in batches if not b.get("gap")]
    counts = {s: sum(1 for b in real if b["status"] == s) for s in ("green", "yellow", "red")}
    gaps = [b for b in batches if b.get("gap")]
    st.subheader(f"Batch trace ({len(real)} batch{'es' if len(real) != 1 else ''})")
    st.markdown(f"🟢 {counts['green']} all good · 🟡 {counts['yellow']} worked, but under 10 articles · "
                f"🔴 {counts['red']} failed · ⚪ {len(gaps)} gaps (loop not running)")

    def describe(call):
        endpoint = f"/{call['endpoint']}" if call.get("endpoint") else "unknown endpoint"
        if not call["ok"]:
            return f"{call['slot']}: FAILED ({call['error'] or call['http_status']}) · {endpoint}"
        return f"{call['slot']}: {call['returned']} articles, {call['new']} new · {endpoint}"

    label = {"green": "🟢 OK", "yellow": "🟡 Short", "red": "🔴 Failed", "progress": "⏳ Running"}
    rows = []
    for b in batches:
        if b.get("gap"):
            rows.append({"Batch (ET)": f"{b['from'].astimezone(ET):{TIME_FMT}} → {b['to'].astimezone(ET):%I:%M %p}",
                         "Status": "⚪ Gap",
                         "Call 1": f"no calls for {b['minutes']} min (~{b['missed_ticks']} ticks missed)",
                         "Call 2": "", "_status": "gap"})
            continue
        cs = sorted(b["calls"], key=lambda c: (c["tick_call"] or 0, c["fetched_at"]))
        status, call2 = b["status"], describe(cs[1]) if len(cs) > 1 else "— not made (credit limit?)"
        if len(cs) < fetch.REQUESTS_PER_TICK and now - b["started_at"] < timedelta(minutes=2):
            status, call2 = "progress", "… in progress"  # page refreshed between the two calls
        rows.append({"Batch (ET)": b["started_at"].astimezone(ET).strftime(TIME_FMT),
                     "Status": label[status], "Call 1": describe(cs[0]), "Call 2": call2, "_status": status})
    trace = pd.DataFrame(rows)
    tint = {"green": "rgba(40, 160, 90, 0.25)", "yellow": "rgba(220, 180, 0, 0.30)",
            "red": "rgba(220, 50, 50, 0.35)", "gap": "rgba(150, 150, 150, 0.20)",
            "progress": "rgba(80, 140, 220, 0.25)"}
    st.dataframe(
        trace.drop(columns="_status").style.apply(
            lambda row: [f"background-color: {tint[trace.loc[row.name, '_status']]}"] * len(row), axis=1),
        hide_index=True, width="stretch")
    st.caption("One row per 15-minute tick, newest first. Each tick makes its 2 calls one after the other. "
               "Green: both calls worked and returned 10 articles. Yellow: no errors, but a call returned "
               "fewer than 10 (or only one call was made). Red: a call failed (HTTP error, API error, "
               "network problem or unreadable file).")

    # ---- every call ---------------------------------------------------------
    st.subheader(f"Every call ({len(calls)})")
    log = calls.sort_values("fetched_at", ascending=False).assign(
        Status=lambda d: d["ok"].map({True: "ok", False: "FAILED"}),
        **{"Time (ET)": lambda d: d["fetched_at"].dt.tz_convert(ET).dt.strftime(TIME_FMT)},
        Titles=lambda d: d["with_title"].astype(str) + "/" + d["returned"].astype(str),
        Snippets=lambda d: d["with_snippet"].astype(str) + "/" + d["returned"].astype(str),
        Sentiment=lambda d: d["valid_sentiment"].astype(str) + "/" + d["returned"].astype(str),
        Endpoint=lambda d: d["endpoint"].map(lambda e: f"/{e}" if e else "unknown"),
    )
    st.dataframe(
        log[["Time (ET)", "slot", "Endpoint", "query", "Status", "http_status", "returned", "new", "repeats",
             "dup_flagged", "Titles", "Snippets", "Sentiment", "span_min", "lag_h", "error"]]
        .rename(columns={"slot": "Company", "query": "Query", "http_status": "HTTP", "returned": "Returned",
                         "new": "New", "repeats": "Repeats", "dup_flagged": "Syndicated",
                         "span_min": "Span (min)", "lag_h": "Lag (h)", "error": "Error"}),
        hide_index=True, width="stretch")
    st.caption("Titles / Snippets / Sentiment: how many returned articles have a real title, a snippet, and a "
               "valid sentiment label with scores adding up to ~100. Lag = hours from the newest article's "
               "publish time to the call (free plan delay is ~12 h).")

    # ---- reference ----------------------------------------------------------
    st.subheader("Companies and queries")
    current = {c["slot"]: c["params"]["q_in_title"] for c in fetch.COMPANIES}
    used = (calls.groupby(["slot", "query"], dropna=False)["fetched_at"].agg(["size", "min", "max"])
            .reset_index())
    ref = []
    for c in fetch.COMPANIES:
        versions = used[used["slot"] == c["slot"]]
        queries = list(versions["query"]) + ([] if current[c["slot"]] in set(versions["query"]) else [current[c["slot"]]])
        for q in queries:
            v = versions[versions["query"] == q]
            ref.append({"Company": c["slot"], "Tickers": ", ".join(c["tickers"]), "Query (searched in titles)": q,
                        "In use now": "yes" if q == current[c["slot"]] else "no",
                        "Calls": int(v["size"].iloc[0]) if len(v) else 0,
                        "First used (ET)": v["min"].iloc[0].astimezone(ET).strftime(TIME_FMT) if len(v) else "—",
                        "Last used (ET)": v["max"].iloc[0].astimezone(ET).strftime(TIME_FMT) if len(v) else "—"})
    st.dataframe(pd.DataFrame(ref), hide_index=True, width="stretch")
    st.caption("One row per query each company has used, read from the saved calls, plus the query the "
               "collector will send now. Each query is sent as q_in_title to both /news and /market. Words in "
               "double quotes must appear together as an exact phrase; OR matches either term. The Query "
               "column in Every call shows which query each call sent.")

page()
