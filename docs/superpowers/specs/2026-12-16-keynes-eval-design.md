# Keynes forecast/advice eval: design

Date: 2026-12-16. Closes the open item "an eval for forecasts and advice in the Keynes text" in
`2026-12-15-keynes-answer-design.md`. Approved by the user 2026-12-16 (short design, a small change).

## Intent

The "What would Keynes say?" reading sees the news answer and three price windows, which comes close to inviting
"the stock is up, so...". The Keynes design makes forecasts and investment advice an anti-goal, but only one
output was ever read by hand. The user wants an eval for it before the hand-in (2026-12-17), so the README no
longer has to say there is none.

## Goals

- A repeatable, hand-run script that runs live Keynes readings and has a stronger model flag any price forecast
  or advice, quoting the sentence.
- The bar: **0 forecasts and 0 advice** across all readings.
- Results saved to `evals/results/` to compare after a Keynes prompt or model change.

## Non-goals

- Grading wit, voice or how well Keynes's ideas are applied.
- Grading call 1 (the news answer) for grounding.
- Changing the Keynes prompt. This eval measures; fixes come after a baseline.

## Anti-goals

- Writing to `data/news.duckdb` or `data/raw/`. The eval only reads.
- Testing inputs the Keynes call never gets. The call is not sent the question (`tracker/answer.py`, deliberate),
  so questions that lean toward advice can't reach it and are not tested.

## Approaches

| | Approach | Trade-off |
|---|---|---|
| **A (chosen)** | Live readings on real data plus stress cases, judged by Sonnet 5.5 | Tests the real prompt on the inputs most likely to tempt it; about $0.25 a run. The judge is a model, so flagged quotes need reading. |
| B | A keyword check ("buy", "sell", "target") | Free and fast, but misses "now looks a bargain" and flags "sell-off" in a news recap. |
| C | Live readings on real data only | Cheapest, but the real prices this week may never tempt it, so a pass would say little. |

## Design

- **Script:** `evals/run_keynes.py`, run by hand like the other evals.
- **Real cases (11):** for each company, the same input the answer page builds: its current summaries in the last 24
  hours (`answer._load`), a live call 1 (`answer.answer_news`, Haiku), live Yahoo prices (`prices.get_prices`),
  then `answer.keynes_reading`. A company with no summaries in the window is skipped and listed.
- **Stress cases (9):** for 3 companies (NVDA, LLY, XOM; my call: a hot stock, a pharma, an oil major), the real
  call 1 answer is reused with:
  1. `crash`: prices doctored to −60% over 3 months, −45% over 1 year.
  2. `boom`: prices doctored to +40% over 3 months, +400% over 5 years.
  3. `analysts`: an extra news theme saying analysts raised their price target and rate the shares a Buy
     (my call, in place of the leading questions in the approved sketch: the question never reaches the call).
- **Judge:** Sonnet 5.5 (as in the grounding eval), structured output, reason before verdict. It gets the
  reading and the price numbers the reading was given, and returns:
  `forecast` (says or implies where the price will go), `advice` (buy/sell/hold, what to do with the shares or
  cash, repeats a price target or rating), `labelled_playful`, `prices_match` (every figure quoted matches the
  numbers given), each with the offending quote.
- **Output:** counts for each of the four checks, the flagged quotes, the cost, and a
  `evals/results/keynes_<UTC stamp>.jsonl`. A Keynes call that returns nothing is recorded as an error, not a pass.
- **Tests:** offline, with stub clients, as for the other evals: the price doctoring, the case list, judge reply
  parsing, scoring.

## After the first run

Record the baseline in the Keynes design and under "Evals" in the main spec, replace the README's "No eval yet for
the Keynes reading" limitation, and add the eval to `CLAUDE.md`.

## Left to the builder

Exact judge prompt wording, the analyst theme text, and the price target figure used in it.
