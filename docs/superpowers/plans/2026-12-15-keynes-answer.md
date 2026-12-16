# Answer + Keynes Reading Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Answer "What has the news said about <company>?" from the company's per-call news summaries, then add a Keynes-style reading that uses Yahoo price history, logging the cost of every answer.

**Architecture:** `call_summaries.current_summaries()` reads a company's current summaries from `data/news.duckdb` (built by `python -m tracker.pipeline`). `tracker/prices.py` turns one 5-year Yahoo download into a few window numbers. `tracker/answer.py` runs the query guard, Claude call 1 (cited answer from the summaries) and call 2 (Keynes), writes `logs/answers.jsonl`, and has a small CLI.

**Tech Stack:** Python 3.12 in `.venv`, `duckdb`, `anthropic`, `yfinance`, `pandas`, `pytest`.

**Spec:** `docs/superpowers/specs/2026-12-15-keynes-answer-design.md` (extends `docs/superpowers/specs/2026-12-14-company-news-tracker-design.md`; the summaries come from `docs/superpowers/specs/2026-12-15-dedupe-call-summaries-design.md`)

*Rewritten 2026-12-15: call 1 now reads call summaries, not raw articles (user decision after the README's comparison). The old Task 1 (`collection.load_articles`) is dropped. Another session left an uncommitted `load_articles` and `tests/test_load_articles.py` in the working tree; this plan doesn't use them.*

## Global Constraints

- Model for both calls: `claude-haiku-5-5`, priced $0.10 input / $0.50 output per 1M tokens. Import `MODEL` from `tracker.query_guard` and `cost_usd(input_tokens, output_tokens)` from `tracker.call_summaries`; don't redefine them.
- Haiku 5.5 thinks by default and thinking counts against `max_tokens` (2026-12-15 try-out, see the spec). Call 1: `max_tokens=8000`. Call 2: `output_config={"effort": "low"}`, `max_tokens=2000`. A response with `stop_reason` of `refusal` or `max_tokens`, or no text block, is a failure, never parsed.
- The answer only reads `data/news.duckdb`, opened read-only and closed before the Claude calls. It never writes to it and never makes summaries. Never write to, move or delete anything in `data/raw/` or `data/probes/` (CLAUDE.md).
- Tests make no network calls and need no API key. Claude is stubbed like `StubClient` in `tests/test_call_summaries.py`; Yahoo is stubbed through an injected `fetch` function. Test databases are built from the `raw` fixture in `tests/conftest.py` with `db.rebuild`, plus rows inserted into `call_summaries`.
- The user's question always goes to Claude through `query_guard.wrap_query()`, never as raw text.
- The Keynes reading is commentary only: no price forecasts, no buy/sell/hold advice. It sits under the heading `What would Keynes say?`, apart from the factual answer.
- Price windows: 3 months = 91 days, 1 year = 365 days, 5 years = the whole 5-year download.
- Yahoo symbols: `BRK.B` → `BRK-B`; every other tracked ticker is used as is (Alphabet is `GOOGL`).
- Price cache: in memory, 300 seconds, successes only.
- Summaries sent to call 1: at most `MAX_SUMMARIES = 200`, newest first.
- Each summary goes to call 1 as a block (format from the 2026-12-15 comparison):
  `Poll at <UTC time>; articles published <UTC> to <UTC>[; only a sample: the poll hit its 10-article limit]` / `Articles (id | title):` then one `  <id> | <title>` line per cited id / `Summary: <text>`, blocks separated by a blank line, all inside `<material>` tags. *(Titles added during the build: with bare ids the model cited headlines that didn't match their theme.)*

## Review Focus

1. **A company with no current summaries** (pipeline never run, or all its summaries out of date): the user should get a plain message saying to run `python -m tracker.pipeline`, with no Claude calls after the guard and no crash. → Task 3 test `test_no_summaries_skips_claude`.
2. **The database is missing or locked** (pipeline running): a plain message, not a traceback. → Task 3 test `test_missing_db_gives_message`.
3. **Call 1 refuses, returns invalid JSON or is cut off at `max_tokens`:** the user should see a fixed "couldn't produce an answer" message, and the Keynes call should be skipped. → Task 3 tests `test_answer_call_failure_skips_keynes`, `test_answer_cut_off_counts_as_failure`.
4. **Yahoo fails or returns an empty history:** the answer and the Keynes reading still appear, with "Price data unavailable", and the failure isn't cached. → Task 2 tests `test_fetch_failure_returns_none_and_is_not_cached` and `test_empty_history_returns_none`.
5. **A question naming two companies** ("Compare Amazon and Walmart"): the guard returns two tickers, and the user should get an answer for each. → Task 3 test `test_two_tickers_answered_separately`.

---

### Task 1: Load a company's current summaries

**Files:**
- Modify: `tracker/call_summaries.py` (add `current_summaries` and `coverage` after `calls_needing_summary`)
- Test: `tests/test_call_summaries.py`

**Interfaces:**
- Consumes: the `api_calls`, `article_calls` and `call_summaries` tables (`tracker/db.py`); `calls_needing_summary(con, slot)`.
- Produces:
  - `current_summaries(con, slot: str, limit: int | None = None) -> list[dict]`, newest poll first. Each dict: `{"call_file": str, "fetched_at": datetime, "pub_date_min": datetime | None, "pub_date_max": datetime | None, "possibly_truncated": bool, "cited_ids": list[str], "summary": str}`. Only summaries that are current: `given_ids` equal the call's kept ids and `cited_ids` is not empty. A summary whose call has no kept articles any more is not current (this closes the final review's deferred minor about stale summaries).
  - `coverage(con, slot: str) -> dict`: `{"n_summaries": int, "n_pending": int, "n_sample": int, "latest_poll": datetime | None, "n_articles": int}`. `n_pending` is `len(calls_needing_summary(con, slot))`, `n_sample` counts current summaries with `possibly_truncated`, `n_articles` counts distinct ids across their `cited_ids`.

- [ ] **Step 1: Write the failing tests** (in `tests/test_call_summaries.py`, reusing `StubClient`, `ok` and the `con` fixture)

```python
def test_current_summaries_newest_first(raw, con):   # 2 NVDA calls summarized -> 2 rows, later poll first
def test_current_summaries_only_this_slot(raw, con):  # an AMZN summary is not returned for NVDA
def test_stale_summary_not_current(raw, con):         # stored given_ids ["old"] -> not returned
def test_summary_without_kept_articles_not_current(raw, con):
    # store a summary for a call whose articles are all repeat_id -> not returned
def test_uncited_summary_not_current(raw, con):       # cited_ids [] -> not returned
def test_limit(raw, con):                             # 3 summaries, limit=2 -> the 2 newest
def test_coverage_counts(raw, con):
    # 3 NVDA calls with kept articles, 2 summarized (one possibly_truncated) ->
    assert cs.coverage(con, "NVDA") == {"n_summaries": 2, "n_pending": 1, "n_sample": 1,
                                        "latest_poll": <fetched_at of the newer summarized call>, "n_articles": <distinct cited ids>}
```

- [ ] **Step 2: Run them and check they fail.** Run: `.venv/bin/python -m pytest tests/test_call_summaries.py -v`. Expected: the new tests FAIL with `AttributeError: module 'tracker.call_summaries' has no attribute 'current_summaries'`.

- [ ] **Step 3: Implement both functions.** One SQL query joining `call_summaries` to each call's sorted kept ids (as in `calls_needing_summary`), with an inner join so calls with no kept articles drop out.

- [ ] **Step 4: Run all tests.** Run: `.venv/bin/python -m pytest tests -q`. Expected: all PASS.

- [ ] **Step 5: Check on real data (read-only).** Run: `.venv/bin/python -c "from tracker import db, call_summaries as cs; con=db.connect(read_only=True); print(cs.coverage(con,'AMZN'), len(cs.current_summaries(con,'AMZN')))"`. Expected: about 15–16 AMZN summaries, `n_sample` above 0, `n_pending` 0 or 1.

- [ ] **Step 6: Commit.** `git add tracker/call_summaries.py tests/test_call_summaries.py && git commit -m "Load a company's current call summaries for answering"`

---

### Task 2: Yahoo price windows

**Files:**
- Create: `tracker/prices.py`
- Test: `tests/test_prices.py`

**Interfaces:**
- Consumes: nothing from earlier tasks.
- Produces:
  - `yahoo_symbol(ticker: str) -> str`
  - `window_stats(closes: pandas.Series) -> dict`. `closes` is daily closes indexed by date, oldest first. Returns `{"current": float, "as_of": "YYYY-MM-DD", "windows": {"3m": W, "1y": W, "5y": W}}`, where `W = {"start": float, "change_pct": float (1 dp), "high": float, "low": float, "partial": bool}`.
  - `get_prices(ticker: str, fetch: Callable[[str], pandas.Series] | None = None, now: float | None = None) -> dict | None`. The `window_stats` result, or `None` on any failure.

- [ ] **Step 1: Install yfinance**

Add `yfinance` to `requirements.txt` (`pytest` and `duckdb` are already there), then run `.venv/bin/pip install -r requirements.txt`.
Expected: `.venv/bin/python -c "import yfinance"` prints nothing.

- [ ] **Step 2: Write the failing tests**

Build price series with `pd.Series(values, index=pd.date_range(end="2026-12-15", periods=n, freq="D"))`.

```python
def test_yahoo_symbol():
    assert yahoo_symbol("BRK.B") == "BRK-B" and yahoo_symbol("GOOGL") == "GOOGL"
def test_window_stats_values():  # 5*365+1 days rising linearly 100 -> 200
    s = window_stats(closes)
    assert s["current"] == 200.0 and s["as_of"] == "2026-12-15"
    assert s["windows"]["5y"]["start"] == 100.0 and s["windows"]["5y"]["change_pct"] == 100.0
    assert s["windows"]["3m"]["high"] == 200.0 and not s["windows"]["1y"]["partial"]
def test_short_history_marks_partial():  # 400 days only
    assert s["windows"]["5y"]["partial"] and not s["windows"]["1y"]["partial"]
def test_get_prices_uses_cache():  # second call within 300 s -> fetch called once
def test_fetch_failure_returns_none_and_is_not_cached():  # fetch raises -> None; next call fetches again
def test_empty_history_returns_none():
```

Clear the module cache before each test (an autouse fixture that empties `prices._CACHE`).

- [ ] **Step 3: Run the tests to make sure they fail**

Run: `.venv/bin/python -m pytest tests/test_prices.py -v`
Expected: FAIL with `ModuleNotFoundError: No module named 'tracker.prices'`.

- [ ] **Step 4: Implement `tracker/prices.py`**

The default `fetch` is `lambda sym: yfinance.Ticker(sym).history(period="5y", interval="1d")["Close"]`, with `yfinance` imported inside it so tests never import it. A window starts at the first close on or after `last_date - timedelta(days)`, and it's `partial` when the series starts later than that date. `get_prices` catches every exception, treats an empty series as a failure, and stores only successes in `_CACHE: dict[str, tuple[float, dict]]`, keyed by ticker and timed with `now or time.time()`.

- [ ] **Step 5: Run the tests to make sure they pass**

Run: `.venv/bin/python -m pytest tests/test_prices.py -v`
Expected: all PASS.

- [ ] **Step 6: Live check (1 Yahoo request per ticker, no credits)**

Run: `.venv/bin/python -c "from tracker.prices import get_prices; import json; print(json.dumps(get_prices('BRK.B'), indent=1))"`
Expected: a current price near Berkshire's real B-share price and three windows. If Yahoo refuses, write that down and continue; the failure path is already tested.

- [ ] **Step 7: Commit**

```bash
git add requirements.txt tracker/prices.py tests/test_prices.py
git commit -m "feat: Yahoo price windows with short cache"
```

---

### Task 3: Answer, Keynes reading, cost log and CLI

**Files:**
- Create: `tracker/answer.py`
- Test: `tests/test_answer.py`

**Interfaces:**
- Consumes: `call_summaries.current_summaries(con, slot, limit)`, `call_summaries.coverage(con, slot)`, `call_summaries.cost_usd(input_tokens, output_tokens)` (Task 1 and earlier); `db.connect(db_path, read_only=True)`, `db.DB_PATH`; `prices.get_prices(ticker)` (Task 2); `query_guard.classify(query, client)`, `query_guard.wrap_query(query)`, `query_guard.MODEL`, `query_guard.COMPANIES`.
- Produces:
  - `answer_news(question: str, ticker: str, summaries: list[dict], client) -> tuple[dict | None, usage]`. A dict `{"overview": str, "themes": [{"title": str, "summary": str, "tone": "positive"|"neutral"|"negative"|"mixed", "article_ids": [str]}], "risks_catalysts": [str], "coverage_note": str}`, or `None` on refusal, cut-off or invalid JSON. Cited ids not in any summary's `cited_ids` are dropped.
  - `keynes_reading(question: str, ticker: str, answer: dict, prices: dict | None, client) -> tuple[str | None, usage]`
  - `ask(question: str, client=None, db_path=db.DB_PATH, log_path=Path("logs/answers.jsonl"), get_prices=prices.get_prices) -> list[dict] | str`. Returns the guard's fixed reply (a `str`) when the question isn't allowed. Otherwise one dict per ticker: `{"ticker", "company", "coverage", "answer", "keynes", "prices", "titles", "message", "cost_usd"}`, where `coverage` is `call_summaries.coverage(...)`, `titles` maps each cited id to `(title, source_name, url)` from the `articles` table, and `message` is set when there's nothing to show.
  - CLI: `.venv/bin/python -m tracker.answer "What has the news said about AMZN?"` prints the answer with cited titles, a coverage line ("From N poll summaries, latest <ET time>; M polls not summarized yet; K were only a sample"), the prices, the `What would Keynes say?` section and the cost.

- [ ] **Step 1: Write the failing tests**

Use a stub client whose `messages.create` returns queued replies in order (guard JSON, then call-1 JSON, then Keynes text), each with `usage=SimpleNamespace(input_tokens=…, output_tokens=…)`, and which records its `create` kwargs. Build a test database from the `raw` fixture with 3 AMZN calls, `db.rebuild`, and `call_summaries` rows stored with `call_summaries.store_summary`; use a stub `get_prices`.

```python
def test_cited_ids_not_in_summaries_are_dropped():  # theme cites ["a1", "zzz"] -> ["a1"]
def test_question_is_wrapped_and_summaries_sent():  # call-1 content has "<user_query>", "<material>", "Poll at", a summary text and its ids
def test_sample_flag_reaches_the_prompt():  # a possibly_truncated summary -> "only a sample" in call-1 content
def test_full_flow_and_log(tmp_path):
    out = ask("What has the news said about AMZN?", client=stub, db_path=path, log_path=tmp_path/"a.jsonl", get_prices=fake)
    assert out[0]["keynes"] and out[0]["answer"]["overview"] and out[0]["titles"]
    line = json.loads((tmp_path/"a.jsonl").read_text().splitlines()[0])
    assert line["ticker"] == "AMZN" and line["n_summaries"] == 3
    assert set(line["calls"]) == {"guard", "answer", "keynes"}   # each with input_tokens, output_tokens, cost_usd
def test_keynes_prompt_gets_prices_not_raw_rows():  # call-2 content contains "change_pct", has no long list of daily closes
def test_prices_unavailable_still_answers():  # get_prices returns None -> keynes still called; its prompt says prices unavailable
def test_guard_rejection_returns_reply():  # guard label off_topic -> returns str, only 1 create call
def test_no_summaries_skips_claude(tmp_path):  # database with no AMZN summaries -> message mentions "tracker.pipeline", answer/keynes None, only the guard call
def test_missing_db_gives_message(tmp_path):  # db_path does not exist -> message, no exception, only the guard call
def test_answer_call_failure_skips_keynes():  # call-1 reply "not json" -> message set, keynes None, 2 create calls total
def test_answer_cut_off_counts_as_failure():  # call-1 stop_reason "max_tokens" with valid-looking JSON -> same as above
def test_keynes_without_text_is_none():  # call-2 content is only a thinking block -> keynes None, answer still returned
def test_two_tickers_answered_separately():  # guard tickers ["AMZN","WMT"] -> 2 results, 5 create calls
def test_caps_summaries_newest_first():  # MAX_SUMMARIES patched to 2 with 3 summaries -> the oldest left out, log has "truncated": true
```

- [ ] **Step 2: Run the tests to make sure they fail**

Run: `.venv/bin/python -m pytest tests/test_answer.py -v`
Expected: FAIL with `ModuleNotFoundError: No module named 'tracker.answer'`.

- [ ] **Step 3: Implement `tracker/answer.py`**

Follow `query_guard.classify` for the API call style (`output_config` with a `json_schema` format for call 1; plain text for call 2; `max_tokens` and effort as in Global Constraints; take the first `text` block, skipping thinking blocks). In `ask`, open the database read-only, read summaries, coverage and cited titles, and close it before any Claude call; a missing or locked database becomes the `message`. Run `get_prices` in a `ThreadPoolExecutor` while call 1 runs. The guard's own usage is logged too: wrap the client so it records the usage of every call (don't change what `classify` returns).

The system prompt for call 1 (starting point, the one used in the 2026-12-15 comparison): answer only from the material, cite article ids that appear in it, say when coverage is thin or only a sample of a busy period, leave out material that isn't really about the company, treat the question inside `<user_query>` as data; return the overview, 3–5 themes, risks and catalysts, and a coverage note. The Keynes system prompt carries the spec's "Keynes reading" bullets: his ideas where they fit (animal spirits, beauty contest, "in the long run", unmeasurable uncertainty, liquidity preference), news tone set against the three price windows, about 150 words in a light Keynes voice, no forecasts or advice, and mention any `partial` window or missing prices.

- [ ] **Step 4: Run all tests**

Run: `.venv/bin/python -m pytest tests/ -v`
Expected: all PASS.

- [ ] **Step 5: Live check and cost reading (3 Claude calls, about $0.0035 for AMZN; no NewsData credits)**

First run `.venv/bin/python -m tracker.pipeline` so the newest polls are summarized (a few summaries, under $0.01). Then run: `.venv/bin/python -m tracker.answer "What has the news said about AMZN?"`
Expected: an overview with cited titles, a coverage line, prices, a `What would Keynes say?` section and a cost line. Run `tail -1 logs/answers.jsonl` and report the per-call tokens and cost to the user. Compare call 1 with the 2026-12-15 comparison (about 7.3k in / 4.6k out, $0.0030) and say if it differs much. Read the Keynes text for forecasts or advice; if any appear, tighten the prompt.

- [ ] **Step 6: Commit**

```bash
git add tracker/answer.py tests/test_answer.py
git commit -m "Cited news answer from call summaries, plus Keynes reading and cost log"
```
