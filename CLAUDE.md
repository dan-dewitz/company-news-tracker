# Company news tracker

## Where the data lives

All collected data is in `data/`, which is gitignored and so exists only on this machine.

- `data/raw/<UTC date>/*.json`: one untouched NewsData.io API response per call, written by `fetch.py`
  (e.g. `data/raw/2026-12-15/20261215T003033Z_api-2-news_q-GOOGL_language-en.json`).
  `collection.py` reads these, and `monitor.py` reads them through it.
- `data/probes/*.json`: responses from one-off `probe.py` calls. `fetch.py` counts these toward the credit budget.
- `data/rotation_state.json`: the collector's position in its query rotation.
- `logs/fetch.log`: the collector's log.

The raw files can't be rebuilt: past news can't be fetched again, and every call costs API credits.
Never delete, rewrite or move files in `data/raw/` or `data/probes/`. Treat them as append-only.

## Where the design docs live

- `docs/superpowers/specs/2026-12-14-company-news-tracker-design.md`: the main design. Intent, constraints,
  probe findings, and the user's decisions with dates. Read it before changing how data is collected or answered.
- `docs/superpowers/specs/2026-12-15-keynes-answer-design.md`: the answer step with the "What would Keynes say?"
  reading and Yahoo prices. It extends the main spec's "Answering" section. Not built yet.
- `docs/superpowers/plans/2026-12-15-keynes-answer.md`: the step-by-step build plan for that design.
- `docs/superpowers/specs/2026-12-15-dedupe-call-summaries-design.md`: per-company dedup, per-call Haiku summaries,
  DuckDB tables and the pipeline dashboard. Built before the Keynes answer, which will then read call summaries. Not built yet.
- `docs/superpowers/plans/2026-12-15-dedupe-call-summaries.md`: the build plan for that design.

New designs go in `docs/superpowers/specs/YYYY-MM-DD-<topic>-design.md` and their plans in
`docs/superpowers/plans/YYYY-MM-DD-<topic>.md`. Link each new spec from the relevant section of the main spec,
and add it to this list.
