# Dedup, per-call summaries and DuckDB: Design

Date: 2026-12-15
Extends: `2026-12-14-company-news-tracker-design.md` (the "Storage" and "Per-call summaries" sections) and changes
the input of `2026-12-15-keynes-answer-design.md` (call 1 reads call summaries, not raw articles).

## Intent

Calls return the same articles over and over, mostly because a quiet company has no new news since its last poll.
On 2026-12-15, 159 calls returned 1,590 articles, but only 651 were unique per company by article id (about 59%
repeats). Sending repeats to the answer model wastes context and makes a story look bigger than it is.

So, before anything reaches the answer model:

1. **Dedup deterministically, per company.** Each article is kept only in the call where that company first saw
   it. Every later call that returns it again drops it.
2. **Summarize each call with Claude Haiku.** One summary per call, over the articles kept for that call. A call
   happens at one moment, so its summary is a snapshot of "what was new about this company at this point in time".
3. **Answer from those summaries.** At question time, the answer model gets the company's call summaries, not the
   articles.

The raw data stays raw. All of this is derived from `data/raw/`, lives in DuckDB, and can be rebuilt from the raw
files at any time.

## Goals

- A deterministic dedup: the same raw files always give the same kept and dropped articles.
- Counts of what each rule removed, per call and per company, with title-based removals counted on their own.
- DuckDB tables loaded from the raw files: calls, articles, which articles each call returned and what happened to
  them, and call summaries.
- One Haiku summary per call that kept at least one article, with the ids it covers and its token cost.
- A pipeline dashboard that shows, per company, the path from raw articles to what ends up summarized in the
  database.
- Answers built only from the summaries that exist.
- All of it started by hand with one command. No automation.

## Non-goals

- **Relevance filtering.** Off-topic articles (rainforest stories, a shooting outside a Walmart) still get through.
  A separate LLM-as-judge step will check every article later. It isn't designed yet. This build leaves a place for
  it (see "Room for the relevance judge"), and the summary prompt doesn't filter anything.
- Running the pipeline from the collector loop or on a schedule.
- Fuzzy or semantic dedup (embeddings, edit distance). Only exact matches on id and on normalized title.
- Dedup across companies. A story under both Nvidia and Alphabet stays in both companies' summaries, because it is
  probably relevant to both (user decision, 2026-12-15).

## Anti-goals

- Writing to, moving or deleting anything in `data/raw/` or `data/probes/`.
- A dedup whose result depends on run order, timing, or which files happened to be loaded before.
- Losing track of why an article was dropped: every drop has a recorded reason.
- A summary that mentions an article id it wasn't given, or says more than its articles do.

## Approaches

| | Approach | Trade-off |
|---|---|---|
| A | Dedup in code over `collection.py`, summaries appended to `data/derived/call_summaries.jsonl` | Least work now, but adds a file format that DuckDB would later replace. |
| **B (chosen)** | Build the DuckDB tables now. A manual command loads the raw files, runs the dedup and writes summaries to DuckDB | The schema is where the project is going anyway (the brief requires a database). Brings forward the work the main spec planned for last. |
| C | Summarize lazily the first time a company is asked about | No pipeline step, but the first live demo question could take a minute and cost an unknown amount. |

The user picked B, run by hand (2026-12-15).

## Design

### The dedup rules (user decision, 2026-12-15)

Calls are handled per company (`slot`) in order of `fetched_at`, ties broken by file name. Within a call, articles
are handled in the order the API returned them (`position`). Each article gets exactly one outcome, checked in this
order:

1. **`duplicate_flag`**: NewsData marked it `duplicate: true`. This only happens in calls made before
   `remove_duplicate=1` was turned on (34 articles so far).
2. **`repeat_id`**: this company has already kept an article with the same id, in an earlier call or earlier in
   the same call.
3. **`repeat_title`**: this company has already kept an article with the same **normalized title**, which is the same
   story with a different id. On 2026-12-15 this rule caught 36 articles beyond the id rule.
4. **kept**: the article is first-seen for this company in this call.

**Normalized title**: lowercase it, remove a trailing outlet suffix (` - ` or ` | ` followed by up to 40 characters
at the end), remove everything but letters, digits and spaces, and collapse whitespace. An empty normalized title
never matches anything, so articles without a title are kept or dropped by id only.

A `repeat_title` row records the id of the article it matched (`matched_article_id`), so every title-based drop can
be checked by eye on the dashboard.

Calls that failed (non-200, unreadable file) are loaded into `api_calls` with their error and have no articles.

### DuckDB tables (`data/news.duckdb`)

The command rebuilds every table except `call_summaries` from the raw files on each run. Those tables are derived,
so starting fresh keeps them deterministic. `call_summaries` is kept between runs because summaries cost money.

- `api_calls`: `call_file` (PK, the raw file name), `fetched_at`, `slot`, `tickers`, `endpoint` (`news`/`market`),
  `query`, `http_status`, `ok`, `error`, `n_returned`, `raw_json` (the whole saved file).
- `articles`: one row per (`slot`, `article_id`), taken from the call that kept it. `title`, `description`,
  `url`, `published_at`, `source_name`, `source_priority`, `language`, `sentiment_label`, `duplicate`, plus
  `raw_json` (the article object exactly as returned) so nothing is lost. `first_call_file` is the call that
  kept it.
- `article_calls`: one row for every article in every call, repeats included. `call_file`, `slot`, `position`,
  `article_id`, `normalized_title`, `outcome` (`kept` / `duplicate_flag` / `repeat_id` / `repeat_title`),
  `matched_article_id`. The funnel counts come from this table.
- `call_summaries`: `call_file` (PK), `slot`, `fetched_at`, `pub_date_min`, `pub_date_max`, `given_ids`
  (`VARCHAR[]`, the kept articles the summary was given), `cited_ids` (`VARCHAR[]`, the ids the model says it drew
  on, filtered to `given_ids`), `n_returned`, `possibly_truncated` (all of the call's returned articles were kept,
  so the window since the previous poll was probably not fully covered; main spec), `summary`, `model`,
  `input_tokens`, `output_tokens`, `cost_usd`, `summarized_at`. *(Builder's call: two id columns, so freshness
  checks use `given_ids` and citations use `cited_ids`.)*

A summary is **current** when its `given_ids` match the call's kept ids in `article_calls`. If a change to the
dedup rules (or the relevance judge later) changes a call's kept set, its summary is out of date. The next run
replaces it, and the dashboard counts it until then.

`duckdb` is added to `requirements.txt`.

### The summary call (Claude Haiku 5.5)

- One call per API call with at least one kept article and no current summary. Calls with nothing kept get no
  summary and no LLM call.
- Input: the company name and ticker, the call's `fetched_at`, and its kept articles (id, published time, title,
  description, source, NewsData sentiment label). Article text goes inside tags as data.
- Prompt intent: "What was newly reported about <company> as of <call time>?" A few sentences that use only the
  given articles. It returns structured output: `summary` and `article_ids` (the ids it drew on). Code drops any id
  it wasn't given.
- It doesn't judge relevance. Off-topic articles are summarized like the rest until the judge exists.
- Failures (refusal, cut off at `max_tokens`, invalid output) are logged and skipped, and that call is retried on
  the next run. Use the same Haiku settings and `MODEL` as the Keynes plan (`tracker/query_guard.py`).
- Cost: about $0.001 per summary, so a few hundred calls cost well under $1.

### The command

`.venv/bin/python -m tracker.pipeline`:

1. Read the raw files through `collection.py` (read-only).
2. Rebuild `api_calls`, `articles` and `article_calls` with the dedup rules.
3. Summarize every call that needs a current summary.
4. Print a per-company table: returned, minus each drop reason, kept, calls summarized, calls still needing one,
   and the cost of this run.

Flags: `--no-summaries` (load and dedup only, free), `--slot NVDA` (summarize one company only),
`--limit N` (at most N summary calls, for trying it out cheaply).

It opens DuckDB read-write only while it runs. Close the dashboard first, or let the dashboard retry, because
DuckDB doesn't allow a writer and readers at the same time (main spec constraint).

CLAUDE.md gets a "Running the pipeline" section with this command, when to run it (by hand, before a demo or after
a collection stretch), and the reminder that it only reads `data/raw/`.

### Pipeline dashboard (`pipeline_monitor.py`, Streamlit)

A separate page from the collection monitor. It reads DuckDB read-only:

```
Pipeline: raw → database                       last run: Dec 15 06:10 PM ET
[ Company: all ▾ ]
---------------------------------------------------------------------
Funnel per company (bars or table)
          returned  dup-flag  repeat id  repeat title  relevance*  kept  calls summarized
  NVDA       170        4        60           9          —         97    17 / 17
  BRK.B      150        0       131           2          —         17     6 / 6
  ...
  * relevance judge: not built yet
---------------------------------------------------------------------
Title-based drops (check these): dropped title | matched title | both sources | call times
---------------------------------------------------------------------
Summaries for <company>: call time | pub range | n articles | summary | cost
```

Run it with `.venv/bin/streamlit run pipeline_monitor.py`.

### Answering (change to the Keynes design)

The Keynes plan's call 1 used to load all of a company's articles from `data/raw/`. Now it loads that company's
**current call summaries** from DuckDB, newest first, each with its call time, publication range and article ids.
It cites article ids from those summaries' `cited_ids`, and code still drops any id that isn't among them.

The answer says how far its coverage goes: the latest summarized call time, plus how many of the company's calls
aren't summarized yet. When any of the summaries it uses has `possibly_truncated`, it says coverage of that
period is a sample (main spec). A company with no summaries gets the plain "no news collected yet" path. The query guard
still runs first, and only `in_scope` questions reach this step.

This replaces the Keynes plan's Task 1 (`collection.load_articles`). **Order (user decision, 2026-12-15): this
pipeline is built first.** The Keynes plan is then revised to read call summaries from DuckDB and built on top, so
the answer step is written only once.

### Room for the relevance judge (built 2026-12-16)

*Built as `tracker/relevance.py`; design in `2026-12-15-relevance-judge-design.md`.* The judge will run between dedup and summaries, writing one verdict per kept (`slot`, `article_id`). Articles it
rejects get a new `outcome`, `off_topic`, and the funnel's "relevance" column fills in. Their calls' kept sets
change, so those summaries go out of date and the next run rebuilds them. Nothing else here needs to change.

## Left to the builder

- Exact prompt wording and output schema for the summary call.
- The suffix regex details, tested against the 36 real title matches from 2026-12-15.
- Chart style on the dashboard (Altair, as in `monitor.py`).
- Tests with no network: the dedup rules on hand-made raw files (id repeats, title repeats, same story under two
  companies, `duplicate` flag, empty titles, ties in `fetched_at`), determinism (two runs give the same tables),
  `call_summaries` surviving a rebuild, stale-summary detection, and the summary call with a stubbed client.
