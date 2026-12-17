# Company news tracker

Collects news about 11 companies from NewsData.io (free plan) every 15 minutes, keeps every raw response, and
answers "What has the news said about <TICKER>?" with a few key points on the story, Yahoo share prices and a
playful "What would Keynes say?" reading, which is the main part of the answer.

Companies: Nvidia (NVDA), Berkshire Hathaway (BRK.B), Alphabet (GOOGL), Eli Lilly (LLY), Amazon (AMZN),
GE Aerospace (GE), Walmart (WMT), ExxonMobil (XOM), NextEra Energy (NEE), Linde (LIN), Welltower (WELL).

## How it works

```
fetch.py, every 15 min ──> data/raw/<date>/*.json      untouched API responses, append-only
                                   │
python -m tracker.pipeline  (by hand)
   load + dedup per company ──> data/news.duckdb       api_calls, article_calls, articles
   relevance judge (Haiku)  ──> article_relevance      off-topic articles marked, kept in the database
   summary per poll (Haiku) ──> call_summaries         what was newly reported at that poll, with cited ids
                                   │
python -m tracker.answer / app.py
   query guard (Haiku) ──┬──> story: 2-4 key points from the summaries (Haiku), shown first
                         └──> Keynes reading from the summaries and Yahoo prices (Haiku), at the same time
```

Everything after `data/raw/` can be rebuilt from it. Verdicts and summaries are kept between pipeline runs,
because they cost Claude calls.

## How to run it

**Setup** (Python 3.12):

```bash
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
ant auth login
```

- The collector needs a NewsData.io key: `NEWSDATA_API_KEY` in the environment or in `.env` (gitignored).
- Claude calls use the login from `ant auth login`; no key is stored in the repo.

**Collect** (runs until stopped; 2 credits a tick, 192 a day):

```bash
caffeinate -is bash -c 'while true; do python3 fetch.py >> logs/fetch.log 2>&1; sleep 900; done'
```

`python3 fetch.py --dry-run` shows what the next tick would fetch without spending credits. Watch collection with
`.venv/bin/streamlit run monitor.py`.

**Build the database** (by hand, before a demo or after a stretch of collection):

```bash
.venv/bin/python -m tracker.pipeline --no-summaries
```

That loads and dedups for free. Then judge and summarize everything new (about $0.0003 an article and $0.0004 a
poll):

```bash
.venv/bin/python -m tracker.pipeline
```

`--slot WELL` limits judging and summaries to one company, and `--limit N` caps the Claude calls.
`.venv/bin/streamlit run pipeline_monitor.py` shows the funnel from raw articles to summaries, per company.

**Ask** (about $0.002 a question; the key points arrive in a few seconds, Keynes in about 12):

```bash
.venv/bin/python -m tracker.answer "What has the news said about AMZN?"
```

Or in the answer page:

```bash
.venv/bin/streamlit run app.py
```

Each answer's tokens and cost per call go to `logs/answers.jsonl`.

**Tests** (no network, no Claude calls):

```bash
.venv/bin/python -m pytest tests -q
```

**Evals** (live Haiku calls, under $0.05 each):

```bash
.venv/bin/python evals/run_query_guard.py
```

```bash
.venv/bin/python evals/run_relevance.py
```

## Steps followed

1. **Design first** (2026-12-14). Wrote the main design: goals, anti-goals (going over the credit limit,
   unsupported summaries, rainforest stories counted as Amazon news), and three approaches. Picked Python,
   DuckDB, a polling loop and Streamlit as the least code that still demos like an app.
2. **Collect before modelling** (2026-12-15). Collection only builds up while the poller runs (the free plan has
   no archive), so `fetch.py` came first: standard library only, saving each response untouched. The database
   schema waited for real data.
3. **Probe the API** (39 credits). Settled the endpoint, searching company names in titles, the
   companies' query words, `remove_duplicate=1`, and alternating the `/news` and `/market` endpoints.
   Findings are in the main spec.
4. **Monitor and guard.** A Streamlit monitor to watch collection, and a Haiku query guard so only questions
   about the tracked companies reach the answer step. Its eval: 158 cases, 158 right allow/block decisions,
   0 attacks let through.
5. **Dedup, DuckDB and per-poll summaries.** Deterministic per-company dedup, the DuckDB tables, one Haiku
   summary per poll, the manual pipeline command and its dashboard.
6. **Compare answering from summaries with answering from all articles** on the Amazon question (table
   below), which settled the approach.
7. **The answer step.** A cited answer from the summaries, Yahoo price windows, the Keynes reading and a cost
   log, then a final review that led to surviving API errors, keeping the Keynes call away from advice, and
   capping citations.
8. **The relevance judge.** A Haiku check that each article is really about its company, with a synthetic eval
   of 148 cases. Prompt version 3 rejected no real news.
9. **The answer page** (2026-12-16). `app.py`, a Streamlit front end for the same answer step.
10. **Story first, Keynes as the main event** (2026-12-17). The overview, themes and risks became 2-4 key points
    shown as soon as they're back, and Keynes reads the poll summaries directly, in parallel. Its eval ended at
    0 forecasts and 0 advice after a prompt line keeping liquidity preference about markets.

From step 5 on, each step had a design in `docs/superpowers/specs/` and a build plan in `docs/superpowers/plans/`,
was built test first, got a final code review, and was checked on real data.

## Decisions

### Answer from per-call summaries, not raw articles

Calls return the same articles again and again, mostly for quiet companies. So before anything reaches the
answer model:

1. **Dedup per company.** Each article is kept only in the first call that returned it for that company
   (matched by article id, then by normalized title). On 2026-12-15, 1,610 article copies came down to 618.
2. **Summarize each call.** Claude Haiku 5.5 writes a few sentences on what was newly reported at that poll,
   with the ids of the articles it drew on. Each summary is a snapshot of one point in time. Summarizing all
   114 calls cost $0.04, once.
3. **Answer from the summaries.** The answer model gets a company's summaries, not its articles.

The raw responses stay untouched in `data/raw/`; everything above is rebuilt from them by
`python -m tracker.pipeline`.

**Test (2026-12-15):** "What has the news said about AMZN?", answered twice with the same prompt and model:

| | From all articles | From call summaries |
|---|---|---|
| Material sent | 126 articles | 15 summaries |
| Input tokens | 41,158 | 7,345 |
| Cost per answer | $0.0068 | $0.0030 |
| Time (one model call) | 42 s | 22 s |
| Articles cited | 51 | 29 |

Both answers led with the same story (Nvidia giving Amazon up to 364 days to pay for AI chips) and both left
out off-topic matches such as the rainforest. The article-based answer was broader: it had a theme on security
incidents that the summaries had compressed away. The summary-based answer was as specific on the main
stories, at less than half the cost and time, and its input stays small as articles pile up. Summarizing
Amazon's calls cost $0.0074 once, which pays for itself after about two questions. One run each; answers vary
between runs.

**Citations need titles (found when building the answer step, 2026-12-15):** in the test above, each summary
reached the answer model with a bare list of article ids, so it could tell which poll a story came from but not
which id was which story, and many cited headlines didn't match their theme (a Kindle deal under the Nvidia
story). The answer step now lists each cited article as `id | title` under its summary. Every cited headline
then matched its theme. That raised the answer call to about 11,200 input tokens and $0.0036 (with the query
guard and the Keynes reading, $0.0043 per question): still about a quarter of the input of sending all articles.

**Accepted limitation:** each poll returns at most 10 articles, and credits are split evenly across companies.
For busy companies (Nvidia, Alphabet, Amazon) a poll often returns 10 new articles, so some news in between is
missed and the summary is a sample. That's accepted: the aim is an even sample across companies. Summaries from
such polls are flagged, so the answer can say its coverage is a sample.


### Collect raw files first, build the database from them

The free plan can't fetch past news again, so losing data to a parsing bug would be permanent. `fetch.py` only
saves responses; `tracker.pipeline` rebuilds the database from them at any time. DuckDB over Postgres: one file,
no server, enough for a few thousand articles. The catch is one writer at a time, so the dashboards open it
read-only and only while they draw.

### Even polling across companies

Each tick makes 2 requests, one company each, in a fixed round-robin, so every company gets about 17 polls a day
no matter how much news it has. That keeps Nvidia and Amazon from crowding out Linde and Welltower (see the
accepted limitation above).

### A bash loop, not a scheduler

The loop drifts a few seconds a tick and stops if the terminal closes. For two days of collection that's fine;
for unattended collection it would be a launchd agent or a small always-on server.

### Haiku for every Claude step

Claude Haiku 5.5 for the guard, the relevance judge, summaries, the answer and the Keynes reading. A question
costs about $0.004; judging and summarizing two days of news cost well under a dollar.

### Relevance: losing real news is worse than letting noise in

Each company has only a few dozen articles, so one wrongly dropped story can empty a quiet company's answer. The
judge's eval scores "real news wrongly rejected" first (target 0), and a judge that fails keeps the article.

### Keynes is commentary, not advice

The Keynes call gets the answer and the price windows but not the user's question (which might ask for advice),
and its prompt rules out forecasts, price targets and buy/sell/hold. That rests on the prompt: an eval for it
is still to do.

## Limitations and what would change

- **A sample, not all the news:** 10 articles a poll on the free plan. A paid plan would allow paging and more
  polls for busy companies.
- **Searching names in titles** misses headlines that say only "Buffett" or a drug name.
- **Tone** is only per theme, from the answer model. Per-article tone (NewsData's label, or a Claude score per
  company) is not used.
- **The Keynes reading** has an eval (`evals/run_keynes.py`): in the baseline, 0 forecasts across 19 readings,
  including price crashes, booms and analysts' Buy ratings, but 2 oblique nudges toward holding cash and 2 price
  changes misstated as multiples. An earlier run also caught it repeating an analyst's price target and rating,
  which its prompt forbids. Readings vary between runs. The prompt is unchanged so far. The news answer itself (call 1) has no eval yet.
- **The collector** doesn't survive a reboot (see above).

## Where the docs are

- `docs/superpowers/specs/2026-12-14-company-news-tracker-design.md`: the main design, probe findings and
  eval baselines.
- `docs/superpowers/specs/`: one design per step; `docs/superpowers/plans/`: their build plans.
- `CLAUDE.md`: where the data lives and how to run the pipeline.
