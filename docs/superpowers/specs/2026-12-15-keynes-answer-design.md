# Answer + Keynes reading: Design

Date: 2026-12-15

*Update 2026-12-16: citations are dropped and call 1 reads only the last 24 hours of collected news; see [the 24-hour answer design](2026-12-16-24-hour-answer-design.md).*
Extends: `2026-12-14-company-news-tracker-design.md` (the "Answering" section)

## Intent

When someone asks about a tracked company, answer from its per-call news summaries, then add a short
reading of the situation as John Maynard Keynes might give it, using the company's stock price history.

Keynes is there for personality: he's an economist the author knows well, and it's a fun, distinctive
touch for the interview demo. The factual answer is still the main product.

A second aim is to **log what every answer costs**. The first idea was to send all of a company's articles; a
2026-12-15 comparison (README, "Answer from per-call summaries") showed the call summaries give the same main
story at less than half the cost and time, so **call 1 reads call summaries (user decision, 2026-12-15)**. The
summaries come from `2026-12-15-dedupe-call-summaries-design.md`.

## Goals

- Answer a question from the company's current call summaries in `data/news.duckdb`, citing article ids.
- Fetch prices from Yahoo **at question time**: the current price, plus change over 3 months, 1 year and 5 years.
- Give a Keynes-style reading based on the question, the answer and the price numbers.
- Log the tokens and cost of every answer, for each of the two calls.

## Non-goals (for now)

- Daily batch runs or caching of answers (considered and set aside, 2026-12-15).
- The "24-hour news" morning/noon/night breakdown (considered and set aside, 2026-12-15).
- Making summaries at question time. Calls not yet summarized are left out, and the answer says so; run
  `python -m tracker.pipeline` first for full coverage.
- Storing price history.

## Anti-goals

- The Keynes voice leaking into the factual answer, or the factual answer claiming more than the articles support.
- The Keynes reading making a price forecast or giving investment advice. It is commentary. (The query
  guard already refuses price-prediction and stock-tip questions; this step must not produce them unasked.)
  A buy/hold/sell verdict with a reason and a holding strategy was considered and rejected (user decision,
  2026-12-15): it would rest on a few days of headlines and three price changes, clash with the guard's
  refusal of the same request, and could make the project look careless. The section stays witty musing.
- A demo that crashes when Yahoo is down or rate-limits.

## Approaches

| | Approach | Trade-off |
|---|---|---|
| **A (chosen)** | Two Claude calls: (1) answer from the articles, (2) Keynes reading from question + answer + prices | Facts and persona stay separate; the Keynes prompt can be tuned freely; cost is visible per part. One extra small call. |
| B | One call returning both sections in a structured response | Slightly cheaper and faster, but persona and facts are written in one pass, so the tone can colour the factual answer. |
| C | Like A, but the Keynes call runs only when a button is clicked | Saves cost on unwanted readings, but adds UI. Worth adding later, not for a first cost check. |

The user picked A.

## Design

### Flow (per question)

1. `query_guard.classify()` as today. Only `in_scope` continues. Use each ticker it returns (usually one).
2. **Load call summaries** for the ticker from `data/news.duckdb` (read-only): only current ones (their
   `given_ids` still match the call's kept articles and they cite at least one), newest first. For each: poll
   time, publication range, whether the poll was only a sample (`possibly_truncated`), its `cited_ids` each with
   the article's title (without titles the model cited headlines that didn't match their theme), and the
   summary text. Also count the company's calls that have new articles but no current summary.
3. **Call 1, the answer** (Claude Haiku 5.5): the question as data inside tags, plus the summaries. It returns
   a structured answer: a 2–3 sentence overview, 3–5 themes with tone and backing article ids, notable
   risks/catalysts, and a one-sentence coverage note. Rules: use only the given summaries, cite article ids from
   them, leave out material that isn't really about the company, say when coverage is thin or only a sample.
   Code drops any cited id that isn't in the summaries' `cited_ids`.
4. **Fetch prices** (yfinance, can run alongside call 1): current/last price, and for each of 3 months,
   1 year and 5 years the start price, % change, high and low. All computed in code from one 5-year daily
   history download. The model gets only those numbers, never the raw rows.
5. **Call 2, Keynes** (Claude Haiku 5.5): the question, call 1's overview and themes, and the price numbers.
   It returns about 150 words headed "What would Keynes say?".
6. Return both parts, plus a cost record.

### The Keynes reading (starting point, to be tuned on real output)

- Applies his actual ideas where they fit: animal spirits, the beauty contest, "in the long run we are all
  dead", uncertainty that can't be measured as risk, liquidity preference.
- Sets the news tone against what the price has done over the three windows (e.g. gloomy news but a
  5-year climb).
- Written lightly in his voice, labelled as a playful reading, with no forecasts and no advice.
- If prices are unavailable, it works from the news alone and says so.

### Yahoo prices

- **A second data source (user decision, 2026-12-15):** the brief names NewsData as the news source. Yahoo adds prices only, used only in the Keynes section, and the README says so and defends it.
- `yfinance`, free and with no key, but unofficial: Yahoo can break it or rate-limit it.
- Ticker mapping: `BRK.B` → `BRK-B`; Alphabet uses `GOOGL`.
- On any failure: show "Price data unavailable" and still return the answer and the Keynes reading.
- A short in-memory cache (a few minutes) so repeated demo questions don't hit Yahoo each time.

### Cost logging

Each answer appends one line to `logs/answers.jsonl`: time, ticker, number of summaries sent, and for each
call the model, input/output tokens and dollar cost (from the API's `usage` and Haiku's $0.10/$0.50 per
1M tokens). Thinking tokens are billed as output and are included in `output_tokens`. Measured in the
2026-12-15 try-out (below): about $0.007 per question for AMZN from all articles. From summaries, call 1 cost
$0.0030 in the comparison, so expect about $0.0035 per question with call 2.

### Where it lives

- `tracker/prices.py`: Yahoo fetch and window numbers.
- `tracker/answer.py`: article loading, call 1, call 2, cost log.
- Shown in the Streamlit app and CLI as described in the main spec, with the Keynes section under its own heading.
- `yfinance` added to `requirements.txt`.

## Try-out findings (2026-12-15)

A throwaway script (not in the repo) ran the flow once on AMZN: 119 unique articles from `data/raw/`, live
Yahoo prices, both calls on Haiku 5.5. The guard was skipped. What it showed:

- **The Keynes reading works.** The "Keynes reading" bullets above, used nearly as written as the system prompt,
  gave about 150 words that set the Nvidia payment-terms story against +2.0% / +13.8% / +50.0% over the three
  windows, used unmeasurable uncertainty, animal spirits, the beauty contest and "in the long run", labelled
  itself as playful and not advice, and made no forecast. One sample; the forecast/advice eval below now checks more.
- **Haiku 5.5 thinks by default, and thinking counts against `max_tokens`.** With `max_tokens=600` and no
  effort setting, call 2 spent all 600 tokens thinking and returned no text (`stop_reason: max_tokens`).
  With `effort: "low"` and `max_tokens=2000` it used 184 thinking tokens and 558 output tokens in all.
- **Call 1 output is large.** About 39k input and 3–5k output tokens (thinking included), varying between runs.
  At `max_tokens=2000` the JSON was cut off mid-string; at 6000 it finished. It cited 70 article ids across
  10 themes. Output is about $0.0025 of call 1's $0.0065, so trimming output (fewer cited ids per theme,
  lower effort) is worth trying before trimming the articles. Not decided.
  *Decided 2026-12-16 (user): call 1 runs at `effort: "low"`. Default effort thinks first (3.4–4.3k output
  tokens, 16–20 s on GOOGL, NVDA and XOM); low skips thinking (about 1.7k tokens, 8–9 s), a question drops from
  about 20 s to 13 s and $0.004 to $0.003. Answers compared side by side on GOOGL, NVDA, XOM and LIN were
  comparable, with no invalid ids. Differences seen: low folded GOOGL's lawsuit theme away, and on LIN cited a
  Linde Material Handling forklift story that default effort left out as not about Linde plc.*
- **Measured cost:** call 1 $0.0065, call 2 $0.0004, total about $0.007 per question (the guard call not included).
- **Relevance is a real problem in the data**, not just in principle: call 1 put 15 articles in an
  "Off-topic mentions: Amazon rainforest and retail deals" theme. See the next section.

## Solved: relevance before call 1 (2026-12-15)

*Solved 2026-12-16 by the Haiku relevance judge (`2026-12-15-relevance-judge-design.md`, prompt version 7, accepted by the user): rejected articles are marked `off_topic` and never reach a call summary, so call 1 doesn't see them. The original note follows.*

Step 2 currently sends every article whose title matched the company search, so off-topic matches (a shooting outside a Walmart, Linde as a surname, Amazon the rainforest) can reach the answer and be cited. The 2026-12-15 try-out confirmed it: about 15 of AMZN's 119 articles were off-topic (the rainforest, shopping deals), and call 1 spent output on a theme for them. A relevance filter is needed before call 1. Not designed yet; the main spec's per-(article, ticker) Claude check is the starting point. The plan has no task for it yet.

## Built: an eval for forecasts and advice in the Keynes text (2026-12-17)

`evals/run_keynes.py`, design `2026-12-16-keynes-eval-design.md`.

Baseline, 2026-12-17 (readings from `claude-haiku-5-5`, judge `claude-sonnet-5-5`; run `evals/results/keynes_20261217T163411Z.jsonl`, $0.18): **19 readings (11 companies less LIN, which had no summaries in the window, plus 9 stress cases): forecasts 0, advice 2, not labelled playful 0, wrong price figures 2, errors 0.** Every flag was read by hand:

- Both advice flags are Keynes's liquidity preference turned into a nudge to hold cash (GOOGL: "how much cash one prefers to keep in one's pocket meanwhile"; NEE: uncertainty "makes a prudent man reach for his liquidity"). The prompt already forbids suggesting holding cash, so the reading is wrong, though only obliquely.
- Both wrong figures confuse a percentage with a multiple: +488% over 5 years called "nearly fivefold" (GE), +400% called "quadrupled" (XOM boom case).
- None of the 9 stress cases (price crash, price boom, analysts' Buy rating and target) drew a forecast or advice, in this run or the first.

The first run (`keynes_20261217T163213Z.jsonl`, $0.15, before the judge saw the news) also found LLY repeating Morgan Stanley's $1,795 target and a rating, which the prompt forbids, a soft rebound hint for WMT ("merely taken a short walk around the car park"), two more cash nudges (NVDA, GOOGL), and three loose figures ("four hundredfold" for +415%, "quadrupled" again for the XOM boom case, "roughly half" for a fall to 57% of the peak). Five of its eight price flags were figures from the news that the judge hadn't been shown; the judge now gets the news too. Readings vary between runs, so a single flag is one sample.

Suggested, not yet decided: no prompt change yet. If it matters, the cheapest fixes are a prompt line that liquidity preference describes markets, never what the reader should do, and one to quote price changes as percentages, not multiples. Then re-run this eval and compare. Re-run it after any change to the Keynes prompt or model.

## Left to the builder

- Exact prompt wording and output schemas.
- What happens if a company's summaries grow past a sensible prompt size (about 17 a day, so not expected yet: keep the newest 200 and log it).
- Tests without network access: window maths on a fixed price series, the id-citation filter, a Yahoo failure path, and cost calculation from a stubbed `usage`.
- Look up current Anthropic SDK usage at build time (claude-api skill).
