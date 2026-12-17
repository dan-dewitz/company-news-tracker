# Company news tracker

## Where the data lives

All collected data is in `data/`, which is gitignored and so exists only on this machine.

- `data/raw/<UTC date>/*.json`: one untouched NewsData.io API response per call, written by `fetch.py`
  (e.g. `data/raw/2026-12-15/20261215T003033Z_api-2-news_q-GOOGL_language-en.json`).
  `collection.py` reads these, and `monitor.py` reads them through it.
- `data/probes/*.json`: responses from one-off `probe.py` calls. `fetch.py` counts these toward the credit budget.
- `data/rotation_state.json`: the collector's position in its query rotation.
- `logs/fetch.log`: the collector's log.
- `data/news.duckdb`: the database built from the raw files by the pipeline (below). Everything in it except
  `call_summaries` and `article_relevance` can be rebuilt at any time; summaries and relevance verdicts cost Haiku
  calls, so they're kept between runs.
- `logs/pipeline.log`: the pipeline's log, including failed judge and summary calls.

The raw files can't be rebuilt: past news can't be fetched again, and every call costs API credits.
Never delete, rewrite or move files in `data/raw/` or `data/probes/`. Treat them as append-only.

## Running the pipeline

The pipeline is run by hand, never automatically: before a demo, or after a stretch of collection.

```bash
.venv/bin/python -m tracker.pipeline --no-summaries   # load data/raw/ into DuckDB, dedup, apply stored verdicts (free)
.venv/bin/python -m tracker.pipeline --slot WELL       # then try one quiet company first (about 16 judge calls)
.venv/bin/python -m tracker.pipeline                  # judge every new article, summarize every call missing one
.venv/bin/python -m tracker.pipeline --no-judge       # summaries only; calls with unjudged articles wait
.venv/bin/streamlit run pipeline_monitor.py           # the funnel from raw articles to summaries
.venv/bin/streamlit run app.py                        # the answer page (about $0.002 a question: key points first, Keynes ~12 s)
```

- It only reads `data/raw/`. It rebuilds `api_calls`, `article_calls` and `articles` from scratch on every run,
  and keeps `call_summaries` and `article_relevance`. A summary is redone only when the articles kept for its call
  change, or when `SUMMARY_VERSION` in `tracker/call_summaries.py` is bumped (change it with the summary prompt).
- `--limit N` caps judge calls and summary calls, but a call is summarized only once all its articles are judged,
  so a small limit on an unjudged backlog judges a few articles and summarizes nothing.
- Relevance: a Haiku judge (`tracker/relevance.py`, about $0.0003 an article) checks each kept article once per
  company. Rejected ones get the outcome `off_topic` and leave the summaries. A call isn't summarized until all its
  kept articles are judged. Changing the judge prompt means bumping `PROMPT_VERSION`, which re-judges everything.
  Its eval is `evals/run_relevance.py` (live calls, about $0.05).
- Summaries have a grounding eval: `evals/run_summary_grounding.py` has Sonnet 5.5 check 3 current summaries per
  company against the articles they were written from (live calls, about $0.40). Re-run it after changing the
  summary prompt or model.
- The Keynes reading has a forecast/advice eval: `evals/run_keynes.py` makes live readings for every company plus
  9 stress cases and has Sonnet 5.5 flag forecasts, advice and wrong price figures (about $0.22). Re-run it after
  changing the Keynes prompt or model.
- Dedup is per company: an article is kept in the first call that returned it for that company (by article id,
  then by normalized title), and dropped from later calls. `--slot NVDA` limits summaries to one company.
- DuckDB allows one writer or several readers. `pipeline_monitor.py` opens the database read-only only while it
  draws, so it can stay open; a refresh during a run says the pipeline is running. If another process holds the
  database, the command says it's in use and exits.

## Where the design docs live

- `docs/superpowers/specs/2026-12-14-company-news-tracker-design.md`: the main design. Intent, constraints,
  probe findings, and the user's decisions with dates. Read it before changing how data is collected or answered.
- `docs/superpowers/specs/2026-12-15-keynes-answer-design.md`: the answer step with the "What would Keynes say?"
  reading and Yahoo prices. It extends the main spec's "Answering" section. Call 1 reads the call summaries in
  `data/news.duckdb`, not raw articles (decided 2026-12-15). Built: `python -m tracker.answer "What has the news said about AMZN?"`.
- `docs/superpowers/plans/2026-12-15-keynes-answer.md`: the step-by-step build plan for that design.
- `docs/superpowers/specs/2026-12-16-answer-page-design.md`: the Streamlit answer page (`app.py`), a front end for
  `tracker.answer.ask()`. Replaces the dashboard sketch in the main spec. Built.
- `docs/superpowers/specs/2026-12-16-24-hour-answer-design.md`: the answer covers news collected in the last 24
  hours (by collection time, not publication time), with no citations in summaries or the answer. Built.
- `docs/superpowers/specs/2026-12-15-dedupe-call-summaries-design.md`: per-company dedup, per-call Haiku summaries,
  DuckDB tables and the pipeline dashboard. Built (`python -m tracker.pipeline`, `pipeline_monitor.py`).
- `docs/superpowers/plans/2026-12-15-dedupe-call-summaries.md`: the build plan for that design.
- `docs/superpowers/specs/2026-12-15-relevance-judge-design.md`: the Haiku relevance judge between dedup and
  summaries, what counts as relevant (user decisions), and its synthetic eval.
- `docs/superpowers/plans/2026-12-15-relevance-judge.md`: the build plan for that design.
- `docs/superpowers/specs/2026-12-16-summary-grounding-eval-design.md`: an eval that checks a sample of per-call
  summaries against their articles with a stronger model. Built; baseline in the main spec.
- `docs/superpowers/plans/2026-12-16-summary-grounding-eval.md`: the build plan for that design.
- `docs/superpowers/specs/2026-12-16-keynes-eval-design.md`: the Keynes forecast/advice eval. Built; baseline in the
  main spec.
- `docs/superpowers/plans/2026-12-16-keynes-eval.md`: the build plan for that design.

- `docs/superpowers/specs/2026-12-17-search-phrasings-design.md`: broader title searches for GE, Exxon, Lilly,
  Berkshire and NextEra (new terms joined with OR), with the probe results. Built.
- `docs/superpowers/plans/2026-12-17-search-phrasings.md`: the build plan for that design.
- `docs/superpowers/specs/2026-12-17-short-story-keynes-first-design.md`: a short story of the news shown
  first, then a longer Keynes reading built straight from the poll summaries; the themes call goes away.
- `docs/superpowers/specs/2026-12-17-keynes-three-dimensions-design.md`: the Keynes reading in three labelled
  sections, in order: beauty contest, animal spirits (with effective demand), liquidity preference.

New designs go in `docs/superpowers/specs/YYYY-MM-DD-<topic>-design.md` and their plans in
`docs/superpowers/plans/YYYY-MM-DD-<topic>.md`. Link each new spec from the relevant section of the main spec,
and add it to this list.
