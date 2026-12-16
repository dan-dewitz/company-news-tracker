# Answer page design (Streamlit, `app.py`)

*Update 2026-12-16: the article links under themes are gone and each answer covers the last 24 hours of collected news; see [the 24-hour answer design](2026-12-16-24-hour-answer-design.md).*

Approved by the user 2026-12-16. Replaces the dashboard sketch in the main spec's "Dashboard (Streamlit, `app.py`)"
section, which assumed a tone on every article.

## Intent

Show the answer to "What has the news said about <company>?" in a page a reviewer can use, not only in the CLI.
The page is a front end for `tracker.answer.ask()`: same guard, same summaries, same Keynes reading, same cost log.

## What the page shows

- A question box with an **Ask** button, and one pill per company that fills in
  "What has the news said about <TICKER>?".
- Per company in the answer:
  - its name and ticker as a heading
  - a coverage line: poll summaries, articles, latest poll in ET, polls not summarized yet, polls that were only a sample
  - the overview
  - one bordered card per theme, with a tone badge (the word, not only the colour) and its cited headlines linked to the articles
  - risks and catalysts, and the coverage note
  - the price and the 3-month, 1-year and 5-year changes, each marked partial when it is; "Price data unavailable" otherwise
  - "What would Keynes say?" under its own heading
  - the cost of the question
- A guard refusal shows as an info message, and a per-company message (no summaries, database busy, answer failed) as a warning.

## Decisions

- **Ask only on Ask.** A question costs about $0.003 and takes about 15 seconds, so the question box and button are a
  form, a spinner shows while it runs, and the answer to the same question is reused for 10 minutes
  (`st.cache_data`, ttl 600). The last answer stays on the page when a pill is clicked.
- **Dropped from the old sketch:** the tone-over-time chart and article table (articles no longer get a tone; only
  themes do), the "last 7 days" window (answers use every current summary), and the collection-status sidebar
  (`monitor.py` shows that).
- **Model text is escaped** before it goes into Markdown: a `$` in "$360" would otherwise start a LaTeX formula,
  and brackets in a headline would break its link.
- Port 8504 in `.claude/launch.json` (8501 is `monitor.py`, 8503 is `pipeline_monitor.py`).

## Approaches considered

- **A page in `app.py` calling `answer.ask()` (chosen):** one code path for the CLI and the page.
- **Adding the answer to `pipeline_monitor.py`:** that page is for the pipeline's operator, and it opens the
  database read-only only while it draws; mixing in a 25-second paid call would muddle both.

## Tests

`tests/test_app.py` drives the page with `streamlit.testing.v1.AppTest` and a stubbed `answer.ask`: no Claude calls.
