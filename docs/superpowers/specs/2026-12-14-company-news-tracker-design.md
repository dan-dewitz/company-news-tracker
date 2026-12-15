# Company News Tracker: Design

Date: 2026-12-14
Brief: kept locally in PROJECT_RULES.md (not committed)

## Intent

A take-home project for a job interview. The app polls NewsData.io (free plan) every 15 minutes for 11 companies, keeps as much of the returned data as possible in a database, and answers "What has the news said about AMZN?" with a summary and a tone measure.

It will mostly be **demoed live** by the author, not run by the interviewers. So it should look like a small working app, setup can rely on API keys the author has, and the README matters as much as the code: the interview is a conversation about the steps taken and the decisions made.

## Goals

- Poll every 15 minutes and stay within 200 credits a day.
- Store every field NewsData returns: the raw response and one typed row per article.
- Tag each article to the ticker(s) it is really about.
- Measure tone per article, per company.
- Answer "What has the news said about <TICKER>?" in a Streamlit dashboard and from a CLI.
- A short README covering how to run it, the steps followed and the decisions made.

## Non-goals

- Production hardening: auth, deployment, monitoring, migrations.
- Historical backfill (the free plan has no archive endpoint).
- Full article text or scraping source sites.
- A polished custom frontend.

## Anti-goals (failure even if it "works")

- Going over the free credit limit or hitting the plan's rate limit.
- Summaries that say things the collected articles don't support. Summaries must draw only on stored articles and cite them.
- Noise posing as signal, such as Amazon rainforest stories counted as AMZN news.
- Over-engineering that undercuts "keep it simple."

## Constraints

- **NewsData free plan** (verify each point against the current docs during the first build step and record findings in the README):
  - 200 credits/day. One request returns up to 10 articles and costs 1 credit.
  - Rate limit of about 30 credits per 15-minute window.
  - `q` is limited to about 100 characters.
  - Free responses omit or paywall some fields (`content`, `sentiment`, `ai_tag`, `ai_summary`...). Store whatever comes back anyway.
  - Data is delayed, and the `latest` endpoint covers only the last ~48 hours, so data only builds up while the poller runs.
- **Credit budget:** 96 ticks/day × 2 requests = 192 credits, leaving 8 for manual testing.
- **DuckDB concurrency:** a database file can have either one read-write process or several read-only ones, not both at once. The poller and the dashboard must not hold connections for long.
- **Demo readiness:** the poller must run for at least a day before the interview to have data worth showing.

## Probe findings (2026-12-15, 7 credits, raw responses in `data/probes/`)

- **API version:** v1 `/api/1/latest` still works, but v2 `/api/2/news` is the documented API, with nested fields (`id`, `url`, `published_at`, `source.*`, `media.*`, `ai.*`). **fetch.py uses v2.**
- **Search:** `q` matches anywhere in the article text. `q=Nvidia` returned 0 of 10 titles mentioning Nvidia. `q_in_title=Nvidia` returned 10 of 10 on-topic. **fetch.py uses `q_in_title`**, and it accepts `OR`.
- **GOOGL vs GOOG:** searching the tickers shared 4 of 10 articles, and the differences were loose matches (ETFs, SpaceX), not share-class-specific news. **Alphabet stays one slot** covering both tickers.
- **Tone is free:** `ai.sentiment` (label plus positive/neutral/negative scores) and `ai.tag` come back on the free plan. `content` and `ai.summary` are paid-only, and `ai.organization`/`ai.region` are Corporate-only. **This replaces the planned Claude tone scoring** (Claude still writes summaries). Caveat seen in the first tick: the same headline from two outlets can get different labels (positive vs neutral).
- **Market endpoint** (`/api/2/market`, `market_id`/`ticker` fields) works on free, but its ticker tags are unreliable (`GOOGLE-UA-UZ`, `GOOA`, `BATS`). Not used.
- **Duplicates:** syndicated copies come back with `duplicate: true`. Store everything and filter at read time.

- **Model choice (user decision, 2026-12-15):** Claude Haiku 5.5 (`claude-haiku-5-5`, $0.10/$0.50 per 1M tokens) for every LLM step to start with, about $0.001 per summary. The model id lives in one config line. Compare against Sonnet/Opus on real data before the demo.

## Approaches considered

| | Approach | Trade-off |
|---|---|---|
| **A (chosen)** | Python, DuckDB, a 15-minute poller loop, Claude for tone and summaries, a Streamlit dashboard and a CLI | Least code that still demos like an app. Streamlit looks generic, and DuckDB needs care with file locks. |
| B | Python, Postgres in Docker, FastAPI, a small web page | More "real" architecture to discuss, but about twice the code and setup, against "keep it simple." |
| C | Poller plus a Jupyter notebook | Cheapest and very transparent, but feels like a script rather than an app, and the live question is less impressive. |

A was picked because it acts more like an app and Streamlit is easy to use.

## Design

### Stack

Python 3.12, managed with `uv`. Libraries: `duckdb`, `httpx`, `anthropic`, `streamlit`, `python-dotenv`, `pytest`. Keys live in `.env` (`NEWSDATA_API_KEY`, `ANTHROPIC_API_KEY`), with a committed `.env.example`.

### Layout

```
tracker/
  config.py      # companies, aliases, query groups, model ids
  newsdata.py    # API client (one request = one credit), credit log
  db.py          # schema, connection helpers (short-lived, retry on lock)
  tagging.py     # article -> tickers via aliases
  tone.py        # Claude tone scoring per (article, ticker)
  poll.py        # one tick: fetch -> store raw -> upsert articles -> tag -> score
  summarize.py   # build the answer for a ticker
  cli.py         # `poll [--once]`, `ask TICKER`, `stats`
app.py           # Streamlit dashboard
tests/
```

### Polling and credit spending

- A simple loop: run a tick, sleep until the next 15-minute mark. `--once` runs a single tick for testing. No scheduler library.
- Each tick makes **2 single-company requests** (`/api/1/latest`, `language=en`, `removeduplicate=1`), moving through the 11 companies in a fixed round-robin order (Alphabet is one slot covering GOOGL and GOOG). Every company gets equal coverage, about 17 polls a day or one every ~82 minutes, so Nvidia and Amazon can't crowd out Linde and Welltower. *(User's strategy, replacing an earlier grouped-OR-query plan.)*
- **Implemented first, on its own:** `fetch.py` (standard library only) saves each response untouched to `data/raw/<UTCstamp>_<slot>.json` with the fetch metadata, and keeps its place in the rotation in `data/rotation_state.json`. It is run by a bash `while … sleep 900` loop under `caffeinate`. Collecting data was the first priority, and raw files mean a later parsing bug can never lose data. Loading into DuckDB comes later, from these files.
- Credit guard: before each request it counts the response files from the last 24 hours and skips if the budget (192) would be exceeded.
- No pagination: following `nextPage` costs credits, and the round-robin is a better use of them.

### Storage (DuckDB, one file `data/news.duckdb`)

- `api_calls`: id, called_at, query, http_status, total_results, n_articles, credits, error, `raw_json` (the full response body).
- `articles`: `article_id` (PK) plus every top-level field NewsData returns, as typed columns where the type is obvious (title, link, description, content, pub_date, pub_date_tz, source_id, source_name, source_url, source_priority, language, image_url, video_url, duplicate...), list fields (creator, keywords, country, category) as `VARCHAR[]`, and `raw_json` for the whole object so nothing is lost. Also first_seen_at and query_group. Upsert on `article_id`.
- `article_companies`: article_id, ticker, matched_alias. Composite PK.
- `article_tone`: article_id, ticker, relevant (bool), score (−1.0 to 1.0), label (negative/neutral/positive), rationale (one sentence), model, scored_at.

### Tagging articles to companies

- Each company has an alias list in `config.py`: names, tickers and common variants (e.g. AMZN: `Amazon`, `AMZN`, `AWS`; GOOGL/GOOG: `Alphabet`, `Google`, `GOOGL`, `GOOG`).
- Match with word-boundary regex over title, description and keywords. Short or ambiguous aliases (`GE`, `LIN`, `WELL`, `NEE`) are matched case-sensitively and only as `$TICKER`, `(NYSE: GE)` or `(NASDAQ: ...)` style patterns.
- Alphabet is a single company with two tickers. It is stored under `GOOGL`, and `GOOG` is accepted as an alias for questions.
- The tone step (below) also returns `relevant`, which catches what regex can't (rainforest stories, Linde as a person's name). Non-relevant rows are excluded from summaries and charts but kept in the database.

### Tone

- *Superseded by the probe findings: tone now comes from NewsData's free `ai.sentiment`. An LLM relevance check, if still needed, also uses Claude Haiku 5.5.* Original plan: during the tick, after tagging, each new (article, ticker) pair is sent to **Claude Haiku 5.5** with title, description, keywords and source, using structured output: `relevant`, `score`, `label`, `rationale`. About 20 new articles per tick, so the cost is small.
- Why an LLM rather than a lexicon (VADER) or FinBERT: tone has to be **about the specific company** (one article can be good for WMT and bad for AMZN), and the same call handles relevance. A lexicon can't do either. Worth discussing as a trade-off in the interview.
- If the Claude call fails, the article is still stored and scoring is retried on the next tick.

### Answering "What has the news said about AMZN?"

- `summarize.py` loads the ticker's relevant articles (newest first, up to 60, optional date window), with each article's tone.
- It computes plain stats without an LLM: article count, date range, average tone, tone by day, top sources.
- It sends the articles (id, date, source, title, description, tone) to **Claude Haiku 5.5** and asks for: a 2–3 sentence overview, 3–5 key themes, each with a tone and the ids of the articles backing it, and notable risks or catalysts. The prompt says to use only the given articles and to say so when coverage is thin.
- It returns a structured result that both the CLI and the dashboard render. Cited ids become links to the source articles.

### Dashboard (Streamlit, `app.py`)

```
[ Ticker: AMZN ▾ ]  [ Window: last 7 days ▾ ]  [ Ask ]
-----------------------------------------------------
42 articles · avg tone +0.21 · 12 sources · last update 14:45
Summary: ... (overview, themes with tone chips and source links)
[ tone over time: daily average line + article dots ]
[ table: date | source | title (link) | tone | rationale ]
-----------------------------------------------------
Sidebar: collection status: credits used today, last poll, articles per ticker
```

Free-text input is also accepted ("What has the news said about AMZN?"), and the ticker is pulled out with a regex over the ticker and company names. No LLM is needed for that.

### CLI

`uv run tracker poll`, `uv run tracker poll --once`, `uv run tracker ask AMZN`, `uv run tracker stats`.

### Testing

pytest with no network access: tagging against hand-picked titles (including traps like the rainforest and "GE" inside words), the credit-budget guard, upserting a recorded NewsData response fixture, and parsing the summarizer output from a stubbed Claude response.

### README

How to run it, the steps followed (in order, kept up to date during the build), and the decisions with their trade-offs: credit plan and query rotation, DuckDB over Postgres, regex tagging plus LLM relevance, LLM tone, citation-backed summaries, and what would change with more time or a paid plan.

## Left to the builder

- Exact alias lists and regexes, refined against real fetched data.
- Prompt wording and output schemas.
- Whether to rebalance the query groups after a day of data shows which names starve.
- Streamlit layout details and chart library (Streamlit's built-in charts or Altair).
- Look up the current Anthropic SDK usage and model ids at build time (use the claude-api skill).
