# Dedup, Call Summaries and DuckDB Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A manual command that loads `data/raw/` into DuckDB, dedups articles per company deterministically, writes one Claude Haiku summary per call over its first-seen articles, and a Streamlit page that shows the funnel from raw articles to summaries.

**Architecture:** `collection.load_records()` reads the raw files (read-only). `tracker/dedupe.py` is a pure function from records to one outcome per (call, article). `tracker/db.py` owns the DuckDB schema and rebuilds every derived table except `call_summaries` from scratch. `tracker/call_summaries.py` makes the Haiku calls. `tracker/pipeline.py` is the CLI, and `pipeline_monitor.py` is the dashboard.

**Tech Stack:** Python 3.12 in `.venv`, `duckdb`, `anthropic`, `streamlit`, `pandas`, `altair`, `pytest`.

**Spec:** `docs/superpowers/specs/2026-12-15-dedupe-call-summaries-design.md` (extends `docs/superpowers/specs/2026-12-14-company-news-tracker-design.md`)

## Global Constraints

- Never write to, move or delete anything in `data/raw/` or `data/probes/` (CLAUDE.md). Tests build their own raw folder under `tmp_path`.
- Database file: `data/news.duckdb`. Every function takes a `db_path` or connection, so tests use `tmp_path / "news.duckdb"`.
- Dedup is per company (`slot`). The same article can be kept under two companies.
- Outcomes, checked in this order: `duplicate_flag`, `repeat_id`, `repeat_title`, `kept`.
- Order: calls by `fetched_at`, ties by file name. Articles by their position in the response.
- Normalized title: lowercase, strip a trailing ` - ` or ` | ` plus up to 40 characters, keep only `[a-z0-9 ]`, collapse whitespace. An empty result never matches.
- Model: import `MODEL` from `tracker.query_guard` (`claude-haiku-5-5`), priced $0.10 input / $0.50 output per 1M tokens.
- Summary call: `output_config={"effort": "low", "format": {"type": "json_schema", ...}}`, `max_tokens=4000`. `stop_reason` of `refusal` or `max_tokens`, no text block, or invalid JSON is a failure: log it, store nothing, and retry on the next run.
- Article text goes to Claude inside `<articles>` tags as data.
- Tests make no network calls and need no API key. Stub Claude like `StubClient` in `tests/test_query_guard.py`.
- Nothing runs automatically. The pipeline is started by hand.

## Review Focus

1. **New raw files arrive between runs:** outcomes for older calls must not change, because a summary stays current only if its call's kept set is stable. → Task 1 `test_adding_later_calls_keeps_earlier_outcomes`.
2. **A run is interrupted partway through the summaries** (Ctrl-C, an API error): summaries already written stay, and the next run does only the rest. → Task 3 `test_failure_midway_keeps_earlier_summaries`.
3. **The dashboard is open while the pipeline runs**, or the database doesn't exist yet: the page shows a plain message ("pipeline is running" / "run the pipeline first"), not a traceback. → Task 5 `test_load_funnel_missing_db_returns_none`, plus the live check.
4. **A failed call or an unreadable raw file:** it's still in `api_calls` with its error, has no articles, and doesn't break the run. → Task 2 `test_failed_call_loaded_without_articles`.
5. **The same headline twice in one call** (two outlets, two ids): the second is `repeat_title`, and its `matched_article_id` is the first. → Task 1 `test_same_title_within_one_call`.

---

### Task 1: Deterministic dedup

**Files:**
- Modify: `collection.py` (add `load_records` after `load_calls`)
- Create: `tracker/dedupe.py`
- Test: `tests/test_dedupe.py`

**Interfaces:**
- Produces: `collection.load_records(raw_dir: Path | None = None) -> list[dict]`. One dict per raw file, ordered by (`fetched_at`, file name): `{"call_file": str, "fetched_at": datetime | None, "slot": str | None, "record": dict | None, "error": str | None, "articles": list[dict]}`. `articles` is `response.results` when it's a list, else `[]`. `record` is `None` for unreadable JSON, and then `fetched_at` comes from the file name, as `load_calls` does.
- Produces: `tracker.dedupe.normalize_title(title: str | None) -> str` and `tracker.dedupe.dedupe(records: list[dict]) -> list[dict]`. One row per article per call: `{"call_file", "slot", "position": int, "article_id": str, "normalized_title": str, "outcome": str, "matched_article_id": str | None, "article": dict}`.
- Article id: `article["id"] or article["article_id"]`. If both are missing, use `f"noid:{call_file}:{position}"` (never matches anything).

- [ ] **Step 1: Write the failing tests.** Helper `raw(tmp_path, name, slot, articles, fetched_at, http_status=200)` writes a file shaped like `fetch.py`'s output into `tmp_path/2026-12-15/`.

```python
def test_normalize_title():
    assert normalize_title("Nvidia beats estimates - Investor's Business Daily") == "nvidia beats estimates"
    assert normalize_title("Nvidia Beats Estimates!") == "nvidia beats estimates"
    assert normalize_title("Q3: AMZN | Reuters") == "q3 amzn"
    assert normalize_title(None) == "" and normalize_title("—") == ""
def test_repeat_id_in_later_call():          # a1 in call 1 and call 2 -> kept, then repeat_id
def test_repeat_title_different_id():        # a1 "Big news - CNBC", a2 "Big News" later -> a2 repeat_title, matched a1
def test_same_title_within_one_call():       # positions 0 and 1 share a title -> 1 is repeat_title, matched_article_id == id at 0
def test_duplicate_flag_wins():              # duplicate: True and also a repeat id -> outcome duplicate_flag
def test_per_company():                      # same id under NVDA then GOOGL -> kept in both
def test_empty_title_matches_nothing():      # two different ids, both titles "" -> both kept
def test_tie_on_fetched_at_uses_file_name(): # same fetched_at, names ...Z_A / ...Z_B -> A's copy kept
def test_deterministic():                    # dedupe(load_records(d)) == dedupe(load_records(d))
def test_adding_later_calls_keeps_earlier_outcomes():
    # outcomes for the first 3 files are equal before and after adding a 4th, later file
```

- [ ] **Step 2: Run them and check they fail.** Run: `.venv/bin/python -m pytest tests/test_dedupe.py -v`. Expected: ImportError / FAIL.

- [ ] **Step 3: Implement `load_records` and `dedupe`.** `dedupe` walks the records in the given order, keeping two sets per slot: kept ids, and kept normalized titles mapped to their article id.

- [ ] **Step 4: Run the tests.** Expected: all PASS. Also run `.venv/bin/python -m pytest tests -q` so the existing tests still pass.

- [ ] **Step 5: Check against real data (read-only).** Run `.venv/bin/python -c "import collection; from tracker.dedupe import dedupe; from collections import Counter; print(Counter(r['outcome'] for r in dedupe(collection.load_records())))"`. Expected: about 34 `duplicate_flag`, about 36 `repeat_title`, and `kept` near 615 at the 2026-12-15 data size (larger as data grows). Print the `repeat_title` pairs and read them. If a suffix rule merges different stories, tighten the regex and add that pair as a test.

- [ ] **Step 6: Commit.** `git add collection.py tracker/dedupe.py tests/test_dedupe.py && git commit -m "Add per-company deterministic dedup over raw files"`

### Task 2: DuckDB schema and loader

**Files:**
- Create: `tracker/db.py`
- Modify: `requirements.txt` (add `duckdb`, `pytest`)
- Test: `tests/test_db.py`

**Interfaces:**
- Consumes: `collection.load_records`, `tracker.dedupe.dedupe`.
- Produces: `DB_PATH = ROOT / "data" / "news.duckdb"`; `connect(db_path=DB_PATH, read_only=False) -> duckdb.DuckDBPyConnection`; `ensure_schema(con) -> None` (creates `call_summaries` only if missing); `rebuild(con, raw_dir=None) -> dict` (drops and recreates `api_calls`, `articles` and `article_calls` in one transaction, returns row counts); `kept_ids(con, call_file: str) -> list[str]` (sorted).
- Columns are exactly as in the spec's "DuckDB tables" section. `call_summaries` holds `given_ids` and `cited_ids` as `VARCHAR[]`, plus `n_returned` and `possibly_truncated BOOLEAN`. `article_calls` also holds `title` and `source_name`, so the dashboard can show title-based drops without a join. `articles` is keyed on (`slot`, `article_id`), from the row whose outcome is `kept`. `raw_json` columns are `JSON`.

- [ ] **Step 1: Install.** Add `duckdb` and `pytest` to `requirements.txt`, then run `.venv/bin/pip install -r requirements.txt`. Expected: `.venv/bin/python -c "import duckdb"` prints nothing.

- [ ] **Step 2: Write the failing tests** (reuse Task 1's `raw` helper by moving it to `tests/conftest.py` as a fixture).

```python
def test_rebuild_counts(tmp_path):            # 2 calls x 2 articles, 1 repeat -> api_calls 2, article_calls 4, articles 3
def test_failed_call_loaded_without_articles(tmp_path):  # http 429 file + an invalid-JSON file -> both in api_calls, ok False, error set, 0 article_calls
def test_rebuild_is_idempotent(tmp_path):     # rebuild twice -> identical SELECT * ORDER BY results
def test_rebuild_keeps_call_summaries(tmp_path):  # insert a call_summaries row, rebuild -> row still there
def test_raw_files_untouched(tmp_path):       # mtimes and bytes of raw files are equal before and after rebuild
def test_kept_ids_sorted(tmp_path):
```

- [ ] **Step 3: Run them and check they fail.** Run `.venv/bin/python -m pytest tests/test_db.py -v`. Expected: FAIL.

- [ ] **Step 4: Implement `tracker/db.py`.** Insert with `executemany`, or build a pandas DataFrame and use `CREATE TABLE AS SELECT * FROM df`. `fetched_at` and `published_at` are `TIMESTAMPTZ`.

- [ ] **Step 5: Run the tests.** Expected: PASS, and the full suite passes.

- [ ] **Step 6: Commit.** `git add tracker/db.py requirements.txt tests/ && git commit -m "Load raw calls and dedup outcomes into DuckDB"`

### Task 3: Per-call Haiku summaries

**Files:**
- Create: `tracker/call_summaries.py`
- Test: `tests/test_call_summaries.py`

**Interfaces:**
- Consumes: `db.connect`, `db.kept_ids`, `query_guard.MODEL`, `query_guard.COMPANIES`.
- Produces:
  - `calls_needing_summary(con, slot: str | None = None) -> list[str]`: call files, oldest first, with at least one kept article and either no summary or one whose `given_ids` differ from `kept_ids`.
  - `summarize_call(con, call_file: str, client) -> dict | None`: makes the Haiku call and returns the row to store, or `None` on failure (the failure is logged).
  - `store_summary(con, row: dict) -> None`: upserts on `call_file`.
  - `summarize_pending(con, client, slot=None, limit=None) -> dict`: loops, storing each summary as it arrives, and returns `{"done": int, "failed": int, "cost_usd": float}`.
  - `cost_usd(input_tokens: int, output_tokens: int) -> float`.
- Output schema: `{"summary": string, "article_ids": string[]}`. `cited_ids` is `article_ids` filtered to `given_ids`, keeping the order.
- `possibly_truncated = n_returned >= 10 and len(given_ids) == n_returned`.
- Each article goes in as one line: `id | published (UTC) | source | sentiment | title — description`. The prompt asks what was newly reported about `<company> (<ticker>)` as of `<fetched_at>`, in 2–4 sentences, using only these articles. It does no relevance filtering.

- [ ] **Step 1: Write the failing tests** (`StubClient` with `usage=SimpleNamespace(input_tokens=..., output_tokens=...)` on the response).

```python
def test_needs_summary_skips_calls_with_nothing_kept(tmp_path):
def test_summary_stored_with_ids_and_cost(tmp_path):   # stub cites [a1, "zzz"] -> cited_ids == ["a1"], given_ids == kept_ids, cost == cost_usd(...)
def test_current_summary_not_redone(tmp_path):        # second summarize_pending makes 0 client calls
def test_stale_summary_redone(tmp_path):              # store a row whose given_ids differ from kept_ids -> listed by calls_needing_summary
def test_refusal_and_cutoff_store_nothing(tmp_path):  # stop_reason "refusal" / "max_tokens" -> None, no row
def test_invalid_json_stores_nothing(tmp_path):
def test_failure_midway_keeps_earlier_summaries(tmp_path):  # 3 calls, stub fails on the 2nd -> done 2, failed 1, 2 rows stored
def test_limit_and_slot(tmp_path):                    # limit=1 -> 1 client call; slot="NVDA" -> only NVDA calls
def test_possibly_truncated(tmp_path):                # 10 returned, 10 kept -> True; 10 returned, 9 kept -> False
def test_articles_sent_inside_tags(tmp_path):         # the user message contains "<articles>" and the article title
def test_cost_usd():
    assert cost_usd(1_000_000, 1_000_000) == 0.60
```

- [ ] **Step 2: Run them and check they fail.** Run `.venv/bin/python -m pytest tests/test_call_summaries.py -v`. Expected: FAIL.

- [ ] **Step 3: Implement it**, following `query_guard.classify` for the call style. Take the first `text` block. Log failures to `logs/pipeline.log` with the call file and the reason.

- [ ] **Step 4: Run the tests.** Expected: PASS, and the full suite passes.

- [ ] **Step 5: Commit.** `git add tracker/call_summaries.py tests/test_call_summaries.py && git commit -m "Summarize each call's first-seen articles with Haiku"`

### Task 4: The pipeline command and CLAUDE.md

**Files:**
- Create: `tracker/pipeline.py`
- Modify: `CLAUDE.md` (add a "Running the pipeline" section)
- Test: `tests/test_pipeline.py`

**Interfaces:**
- Consumes: `db.connect`, `db.ensure_schema`, `db.rebuild`, `call_summaries.summarize_pending`, `call_summaries.calls_needing_summary`.
- Produces:
  - `funnel(con) -> pandas.DataFrame`, one row per slot with columns `slot, returned, duplicate_flag, repeat_id, repeat_title, kept, calls_with_kept, calls_summarized, calls_pending, cost_usd`. The dashboard uses this too.
  - `main(argv: list[str] | None = None, db_path=DB_PATH, raw_dir=None, client=None) -> int`, with the flags `--no-summaries`, `--slot TICKER`, `--limit N`.
- Run as `.venv/bin/python -m tracker.pipeline`. It prints the funnel table and the cost of this run. If the database is locked, it exits with code 1 and prints "Database is in use (close pipeline_monitor.py) and try again."

- [ ] **Step 1: Write the failing tests.**

```python
def test_funnel_columns_add_up(tmp_path):   # returned == duplicate_flag + repeat_id + repeat_title + kept, per slot
def test_no_summaries_makes_no_client_calls(tmp_path):
def test_main_summarizes_and_reports(tmp_path, capsys):  # stub client, exit 0, output contains each slot and "cost"
```

- [ ] **Step 2: Run them and check they fail.** Run `.venv/bin/python -m pytest tests/test_pipeline.py -v`. Expected: FAIL.

- [ ] **Step 3: Implement it.** Create the `anthropic.Anthropic()` client only when summaries will run.

- [ ] **Step 4: Run the tests.** Expected: PASS, and the full suite passes.

- [ ] **Step 5: Add "Running the pipeline" to CLAUDE.md.** It says: run by hand with `.venv/bin/python -m tracker.pipeline` (try `--no-summaries` first, which is free, then `--limit 3`). It reads `data/raw/` only. It rebuilds every table in `data/news.duckdb` except `call_summaries`, which is kept because summaries cost money. Close `pipeline_monitor.py` first. Also add `data/news.duckdb` to the "Where the data lives" list.

- [ ] **Step 6: Run it on real data.** Run `.venv/bin/python -m tracker.pipeline --no-summaries`, then `--limit 3`. Expected: the funnel matches Task 1 Step 5's counts, 3 summaries are written, and the cost is under $0.01. Read the 3 summaries.

- [ ] **Step 7: Commit.** `git add tracker/pipeline.py tests/test_pipeline.py CLAUDE.md && git commit -m "Add manual pipeline command"`

### Task 5: Pipeline dashboard

**Files:**
- Create: `pipeline_monitor.py`
- Test: `tests/test_pipeline_monitor.py`

**Interfaces:**
- Consumes: `pipeline.funnel`, `db.connect(read_only=True)`.
- Produces: `load_funnel(db_path) -> pandas.DataFrame | None`, `load_title_drops(db_path) -> pandas.DataFrame | None` and `load_summaries(db_path, slot) -> pandas.DataFrame | None`. Each returns `None` when the database is missing or locked, and closes its connection before returning.
- Page layout as in the spec's sketch: a header with the last run time (the newest `summarized_at`, or the file's mtime), a company selector, the funnel (an Altair stacked bar of the outcomes per company, plus the table) with a "relevance: not built yet" note, the title-based drops (dropped title, matched title, both sources, both call times), and the chosen company's summaries (call time in ET, publication range, number of articles, the truncated flag, the summary, cost). Times are in US Eastern, as in `monitor.py`. Follow the developing-with-streamlit skill.

- [ ] **Step 1: Write the failing tests.**

```python
def test_load_funnel_missing_db_returns_none(tmp_path):
def test_load_title_drops_pairs(tmp_path):  # one repeat_title -> one row with both titles
```

- [ ] **Step 2: Run them and check they fail, implement, then run them and check they pass.** Run `.venv/bin/python -m pytest tests/test_pipeline_monitor.py -v`.

- [ ] **Step 3: Live check.** Start `.venv/bin/streamlit run pipeline_monitor.py` through `.claude/launch.json` and the preview tools. Check that the funnel, the title drops and the 3 summaries from Task 4 render with no console errors. Then run `.venv/bin/python -m tracker.pipeline --no-summaries` while the page is open and confirm one of two things: the command prints the "in use" message, or the page shows "pipeline is running" on its next refresh. Take a screenshot.

- [ ] **Step 4: Commit.** `git add pipeline_monitor.py tests/test_pipeline_monitor.py && git commit -m "Add pipeline dashboard"`

---

**After this plan:** update the main spec's "Where the code stands" table (Storage, Answering, Dashboard rows), mark this spec as built in CLAUDE.md, and revise `docs/superpowers/plans/2026-12-15-keynes-answer.md` so call 1 reads `call_summaries` (spec section "Answering").
