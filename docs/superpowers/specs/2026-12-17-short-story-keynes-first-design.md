# Short story first, Keynes as the main event

Date: 2026-12-17. Status: built (plan `../plans/2026-12-17-short-story-keynes-first.md`). Extends [the 24-hour answer design](2026-12-16-24-hour-answer-design.md) and
[the Keynes answer design](2026-12-15-keynes-answer-design.md); changes what [the answer page](2026-12-16-answer-page-design.md) shows.

## Intent

The news part of the answer gets cut down to almost nothing, and the Keynes reading becomes the main thing on the page
(user, 2026-12-17). The news part is no longer a list of headlines. It's a few key points on the story the last 24
hours of news tells. It shows up fast, and Keynes follows a few seconds later.

## Goals

- A short "the story so far" for the company: **a few key points** (about 2–4 short bullets) drawn from the poll
  summaries of the last 24 hours. It isn't exact headlines and doesn't quote titles (user decision).
- The story appears in about 3–5 seconds. The page then shows "Keynes is thinking…" until the reading arrives
  (user decision).
- Keynes reads **every poll summary from the last 24 hours plus prices** directly, not a digest of them (user
  decision). That's richer material than today's overview and themes.
- The overview, themes, risks and catalysts, and the coverage note all go away (user decision).

## Non-goals

- No change to collection, dedup, the relevance judge, per-call summaries or the 24-hour window.
- No citations or article titles (unchanged from the 24-hour design).
- No change to the query guard or to Yahoo prices.

## Anti-goals

- Keynes forecasting, giving advice or getting price figures wrong. The Keynes rules stay as they are.
- The short story going vague or padded. If it reads like the old overview, it has failed.
- Keynes taking longer to arrive than he does today (about 15 s for the whole answer).

## Approaches (user picked A, 2026-12-17)

- **A. Two calls in parallel: the short story, and Keynes reading the poll summaries directly. The themes call is
  dropped.** Fastest, and Keynes gets the most material. Cost: the Keynes eval has to be rebuilt around the new input.
  **Picked.**
- B. Keep the themes call as Keynes's input and add a short-story call alongside it. Keynes would have to wait for the
  themes call, so he'd be slower than today, and the themes would be paid for and never shown.
- C. A, plus the themes in a collapsed "More detail" section. That's a third call, and it brings back the detail the
  user wants gone.

## Design

- **Material:** both calls get the same `material(summaries)` block the answer call uses today: one block per poll,
  newest first, marked when a poll was only a sample.
- **Short-story call (Haiku, low effort):** returns 2–4 key points, each one short sentence, plus nothing else. It
  says so when coverage is thin. The question goes in wrapped by `query_guard.wrap_query`, as today. Structured
  output is a list of strings.
- **Keynes call:** the same rules as `KEYNES_SYSTEM`, but the input is the poll-summary material plus prices instead
  of the overview and themes. Length goes from about 150 words to **about 200–250 words** (my call: he's now the
  centre of the page). The question is still not sent.
- **Prices** are fetched while the story call runs. Keynes needs them, so he starts once prices are in. That's usually
  well before the story call finishes.
- **Page (`app.py`):** the title and window line, the coverage line, the key points, then prices, then "What would
  Keynes say?" with a spinner reading "Keynes is thinking…" until the reading arrives, then the cost. The key points
  render as soon as they arrive, without waiting for Keynes. Answers are still reused for 10 minutes.
- **CLI (`python -m tracker.answer`):** prints the same sections in the same order. It may wait for both calls.
- **Failure:** if the story call fails, the page says so in that section and still shows Keynes if he succeeds, and
  the other way round. If both fail, the page shows the existing "Couldn't produce an answer" message.
- **Log (`logs/answers.jsonl`):** calls are named `story` and `keynes` (was `answer` and `keynes`).

## Evals

- `evals/run_keynes.py` builds its cases from the poll summaries (`answer._load`) and prices, without
  `answer_news`. The judge keeps getting exactly the news the reading had, which is now the material block. Its
  baseline was re-run and is recorded in the main spec. Once Keynes had the fuller material, he turned
  liquidity preference into cash nudges more often. Two prompt lines fixed it: liquidity preference describes
  markets, never the reader, and no hinted turns.
- No new eval for the short story. The grounding of the material underneath it is covered by the summary grounding
  eval.

## Left to the builder

- How `answer.py` exposes the two-stage result to the page (for example a function that returns futures, or a
  generator) and how Streamlit caching works with it.
- The exact wording of the short-story prompt and the label on the section (for example "The story so far").
- Keeping the existing pytest coverage for the answer page, the CLI and the Keynes eval in line with the new shape.
