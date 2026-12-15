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
