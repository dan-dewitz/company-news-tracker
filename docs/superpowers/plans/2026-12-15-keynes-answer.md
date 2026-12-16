# Answer + Keynes Reading Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Answer "What has the news said about <company>?" from all collected articles, then add a Keynes-style reading that uses Yahoo price history, logging the cost of every answer.

**Architecture:** `collection.load_articles()` reads a company's articles from `data/raw/`. `tracker/prices.py` turns one 5-year Yahoo download into a few window numbers. `tracker/answer.py` runs the query guard, Claude call 1 (cited answer) and call 2 (Keynes), writes `logs/answers.jsonl`, and has a small CLI.

**Tech Stack:** Python 3.12 in `.venv`, `anthropic`, `yfinance`, `pandas`, `pytest`.

**Spec:** `docs/superpowers/specs/2026-12-15-keynes-answer-design.md` (extends `docs/superpowers/specs/2026-12-14-company-news-tracker-design.md`)

## Global Constraints

- Model for both calls: `claude-haiku-5-5`, priced $0.10 input / $0.50 output per 1M tokens. Import `MODEL` from `tracker.query_guard`; don't redefine it.
- Haiku 5.5 thinks by default and thinking counts against `max_tokens` (2026-12-15 try-out, see the spec). Call 1: `max_tokens=8000`. Call 2: `output_config={"effort": "low"}`, `max_tokens=2000`. A response with `stop_reason == "max_tokens"` or no text block is a failure, never parsed.
- Never write to, move or delete anything in `data/raw/` or `data/probes/` (CLAUDE.md). Tests use their own temporary raw folder.
- Tests make no network calls and need no API key. Claude is stubbed like `StubClient` in `tests/test_query_guard.py`; Yahoo is stubbed through an injected `fetch` function.
- The user's question always goes to Claude through `query_guard.wrap_query()`, never as raw text.
- The Keynes reading is commentary only: no price forecasts, no buy/sell/hold advice. It sits under the heading `What would Keynes say?`, apart from the factual answer.
- Price windows: 3 months = 91 days, 1 year = 365 days, 5 years = the whole 5-year download.
- Yahoo symbols: `BRK.B` → `BRK-B`; every other tracked ticker is used as is (Alphabet is `GOOGL`).
- Price cache: in memory, 300 seconds, successes only.
- Articles sent to call 1: at most `MAX_ARTICLES = 500`, newest first.

## Review Focus

1. **A company with no collected articles** (fresh install, or all of its calls failed): the user should get a plain "no news collected yet" message, with no Claude calls and no crash. → Task 3 test `test_no_articles_skips_claude`.
2. **Call 1 refuses, returns invalid JSON or is cut off at `max_tokens`:** the user should see a fixed "couldn't produce an answer" message, and the Keynes call should be skipped (nothing true for it to build on). → Task 3 test `test_answer_call_failure_skips_keynes`.
3. **Yahoo fails or returns an empty history:** the answer and the Keynes reading still appear, with "Price data unavailable", and the failure isn't cached. → Task 2 tests `test_fetch_failure_returns_none_and_is_not_cached` and `test_empty_history_returns_none`.
4. **A stock with less than 5 years of history**, or a window that starts before the data begins: the window uses the earliest available close and is marked `partial`, so Keynes isn't told "5-year change" for 2 years of data. → Task 2 test `test_short_history_marks_partial`.
5. **A question naming two companies** ("Compare Amazon and Walmart"): the guard returns two tickers, and the user should get an answer for each, not just the first. → Task 3 test `test_two_tickers_answered_separately`.

---

### Task 1: Load a company's articles from the raw files

**Files:**
- Modify: `collection.py` (add `load_articles` after `load_calls`)
- Modify: `requirements.txt` (add `pytest`, `yfinance`)
- Test: `tests/test_load_articles.py`

**Interfaces:**
- Consumes: raw file format as saved by `fetch.py` (`slot`, `http_status`, `response.results[]` with `id`, `published_at`, `title`, `meta_description` or `description`, `source.name`, `ai.sentiment.label`, `duplicate`). The existing private helpers `_parse_time`, `_has_text`, `_valid_sentiment`.
- Produces: `load_articles(slot: str, raw_dir: Path | None = None) -> list[dict]`, newest first. Each dict: `{"id": str, "published_at": datetime | None, "title": str | None, "description": str | None, "source": str | None, "sentiment": str | None}`.

- [ ] **Step 1: Install the new libraries**

Add `pytest` and `yfinance` to `requirements.txt`, then run `.venv/bin/pip install -r requirements.txt`.
Expected: `.venv/bin/python -c "import yfinance, pytest"` prints nothing.

- [ ] **Step 2: Write the failing tests**

Each test writes 2–3 small JSON files into `tmp_path / "2026-12-15"`, named like `20261215T010000Z_AMZN.json` so the sort order is clear, then calls `load_articles("AMZN", raw_dir=tmp_path)`.

```python
def test_only_this_company(tmp_path):        # an NVDA file's articles are not returned for AMZN
def test_dedupes_by_id_keeps_first_seen(tmp_path):  # same id in two calls -> one row
    assert [a["id"] for a in arts].count("a1") == 1
def test_drops_duplicate_flagged(tmp_path):  # article with "duplicate": True is left out
def test_skips_failed_and_unreadable_calls(tmp_path):  # http_status 429 file + a file with "not json" -> ignored, no exception
def test_newest_first_and_fields(tmp_path):
    assert arts[0]["published_at"] > arts[1]["published_at"]
    assert arts[0]["description"] == "meta text"      # from meta_description
    assert arts[0]["source"] == "Reuters"             # from source.name
    assert arts[0]["sentiment"] == "positive"         # from ai.sentiment.label
def test_paywalled_text_becomes_none(tmp_path):  # description "ONLY AVAILABLE IN PAID PLANS" -> None
```

- [ ] **Step 3: Run the tests to make sure they fail**

Run: `.venv/bin/python -m pytest tests/test_load_articles.py -v`
Expected: FAIL with `AttributeError: module 'collection' has no attribute 'load_articles'`.

- [ ] **Step 4: Implement `load_articles(slot, raw_dir=None) -> list[dict]` in `collection.py`**

Read files the same way `load_calls` does (sorted by name), keep only records whose `slot` matches and `http_status == 200`, and read v1 names (`article_id`, `pubDate`, `description`) as a fallback. The sentiment is `None` unless `_valid_sentiment` passes.

- [ ] **Step 5: Run the tests to make sure they pass**

Run: `.venv/bin/python -m pytest tests/ -v`
Expected: all PASS, including the existing `test_query_guard.py`.

- [ ] **Step 6: Commit**

```bash
git add collection.py requirements.txt tests/test_load_articles.py
git commit -m "feat: load a company's articles from raw files"
```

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

- [ ] **Step 1: Write the failing tests**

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

- [ ] **Step 2: Run the tests to make sure they fail**

Run: `.venv/bin/python -m pytest tests/test_prices.py -v`
Expected: FAIL with `ModuleNotFoundError: No module named 'tracker.prices'`.

- [ ] **Step 3: Implement `tracker/prices.py`**

The default `fetch` is `lambda sym: yfinance.Ticker(sym).history(period="5y", interval="1d")["Close"]`, with `yfinance` imported inside it so tests never import it. A window starts at the first close on or after `last_date - timedelta(days)`, and it's `partial` when the series starts later than that date. `get_prices` catches every exception, treats an empty series as a failure, and stores only successes in `_CACHE: dict[str, tuple[float, dict]]`, keyed by ticker and timed with `now or time.time()`.

- [ ] **Step 4: Run the tests to make sure they pass**

Run: `.venv/bin/python -m pytest tests/test_prices.py -v`
Expected: all PASS.

- [ ] **Step 5: Live check (1 Yahoo request per ticker, no credits)**

Run: `.venv/bin/python -c "from tracker.prices import get_prices; import json; print(json.dumps(get_prices('BRK.B'), indent=1))"`
Expected: a current price near Berkshire's real B-share price and three windows. If Yahoo refuses, write that down and continue; the failure path is already tested.

- [ ] **Step 6: Commit**

```bash
git add tracker/prices.py tests/test_prices.py
git commit -m "feat: Yahoo price windows with short cache"
```

---

### Task 3: Answer, Keynes reading, cost log and CLI

**Files:**
- Create: `tracker/answer.py`
- Test: `tests/test_answer.py`

**Interfaces:**
- Consumes: `collection.load_articles(slot, raw_dir)` (Task 1); `prices.get_prices(ticker)` (Task 2); `query_guard.classify(query, client)`, `query_guard.wrap_query(query)`, `query_guard.MODEL`, `query_guard.COMPANIES`.
- Produces:
  - `cost_usd(usage) -> float`: `usage.input_tokens * 0.10/1e6 + usage.output_tokens * 0.50/1e6`.
  - `answer_news(question: str, ticker: str, articles: list[dict], client) -> tuple[dict | None, usage]`. A dict `{"overview": str, "themes": [{"title": str, "tone": "positive"|"neutral"|"negative"|"mixed", "article_ids": [str]}], "risks_catalysts": [str]}`, or `None` on refusal or invalid JSON.
  - `keynes_reading(question: str, ticker: str, answer: dict, prices: dict | None, client) -> tuple[str | None, usage]`
  - `ask(question: str, client=None, raw_dir=None, log_path=Path("logs/answers.jsonl"), get_prices=prices.get_prices) -> list[dict] | str`. Returns the guard's fixed reply (a `str`) when the question isn't allowed. Otherwise one dict per ticker: `{"ticker", "company", "n_articles", "answer", "keynes", "prices", "message", "cost_usd"}`, where `message` is set when there's nothing to show.
  - CLI: `.venv/bin/python -m tracker.answer "What has the news said about AMZN?"` prints the answer, cited titles, the prices, the `What would Keynes say?` section and the cost.

- [ ] **Step 1: Write the failing tests**

Use a stub client whose `messages.create` returns queued replies in order (guard JSON, then call-1 JSON, then Keynes text), each with `usage=SimpleNamespace(input_tokens=…, output_tokens=…)`, and which records its `create` kwargs. Use a temporary raw folder with 3 AMZN articles and a stub `get_prices`.

```python
def test_cost_usd():
    assert cost_usd(SimpleNamespace(input_tokens=1_000_000, output_tokens=1_000_000)) == pytest.approx(0.60)
def test_cited_ids_not_in_input_are_dropped():  # theme cites ["a1", "zzz"] -> ["a1"]
def test_question_is_wrapped():  # call-1 user content contains "<user_query>" and the article ids
def test_full_flow_and_log(tmp_path):
    out = ask("What has the news said about AMZN?", client=stub, raw_dir=raw, log_path=tmp_path/"a.jsonl", get_prices=fake)
    assert out[0]["keynes"] and out[0]["answer"]["overview"]
    line = json.loads((tmp_path/"a.jsonl").read_text().splitlines()[0])
    assert line["ticker"] == "AMZN" and line["n_articles"] == 3
    assert set(line["calls"]) == {"guard", "answer", "keynes"}   # each with input_tokens, output_tokens, cost_usd
def test_keynes_prompt_gets_prices_not_raw_rows():  # call-2 content contains "change_pct", has no long list of daily closes
def test_prices_unavailable_still_answers():  # get_prices returns None -> keynes still called; its prompt says prices unavailable; out[0]["prices"] is None
def test_guard_rejection_returns_reply():  # guard label off_topic -> returns str, only 1 create call
def test_no_articles_skips_claude(tmp_path):  # empty raw dir -> message set, answer/keynes None, only the guard call made
def test_answer_call_failure_skips_keynes():  # call-1 reply "not json" -> message set, keynes None, 2 create calls total
def test_answer_cut_off_counts_as_failure():  # call-1 stop_reason "max_tokens" with valid-looking JSON -> same as above
def test_keynes_without_text_is_none():  # call-2 content is only a thinking block -> keynes None, answer still returned, no crash
def test_two_tickers_answered_separately():  # guard tickers ["AMZN","WMT"] -> 2 results, 5 create calls
def test_caps_articles_newest_first():  # 501 articles -> 500 sent, the oldest left out, log has "truncated": true
```

- [ ] **Step 2: Run the tests to make sure they fail**

Run: `.venv/bin/python -m pytest tests/test_answer.py -v`
Expected: FAIL with `ModuleNotFoundError: No module named 'tracker.answer'`.

- [ ] **Step 3: Implement `tracker/answer.py`**

Follow `query_guard.classify` for the API call style (`output_config` with a `json_schema` format for call 1; plain text for call 2; `max_tokens` and effort as in Global Constraints. Take the first `text` block, skipping thinking blocks). Articles go to call 1 as one compact line each: `id | published date | source | sentiment | title — description`. In `ask`, run `get_prices` in a `ThreadPoolExecutor` while call 1 runs. The guard's own usage is logged too: give `classify` access to the response's usage, or wrap the client so it records the usage of every call (the implementer chooses; don't change what `classify` returns).

The system prompt for call 1 restates the spec rules: use only the given articles, cite ids, say when coverage is thin. The Keynes system prompt carries the spec's "Keynes reading" bullets: his ideas where they fit (animal spirits, beauty contest, "in the long run", unmeasurable uncertainty, liquidity preference), news tone set against the three price windows, about 150 words in a light Keynes voice, no forecasts or advice, and mention any `partial` window or missing prices.

- [ ] **Step 4: Run all tests**

Run: `.venv/bin/python -m pytest tests/ -v`
Expected: all PASS.

- [ ] **Step 5: Live check and first cost reading (3 Claude calls, about $0.007 for AMZN per the try-out; no NewsData credits)**

Run: `.venv/bin/python -m tracker.answer "What has the news said about AMZN?"`
Expected: an overview with cited titles, prices, a `What would Keynes say?` section and a cost line. Run `tail -1 logs/answers.jsonl` and report the per-call tokens and cost to the user. Read the Keynes text for forecasts or advice; if any appear, tighten the prompt. Compare with the try-out (call 1 about 39k in / 3–5k out, call 2 about 1k in / 0.6k out) and say if it differs much.

- [ ] **Step 6: Commit**

```bash
git add tracker/answer.py tests/test_answer.py
git commit -m "feat: cited news answer plus Keynes reading, with cost log"
```
