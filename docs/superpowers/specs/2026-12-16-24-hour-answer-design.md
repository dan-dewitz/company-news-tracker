# 24-hour answer, no citations: design

Short design (a small change). Approved by the user 2026-12-16. Extends the
[Keynes answer design](2026-12-15-keynes-answer-design.md) and the
[answer page design](2026-12-16-answer-page-design.md).

## Intent

Make the answer simpler and plainly time-bounded: "What has the news said about Amazon in the last 24 hours?"
The answer covers one 24-hour window, and nothing in the pipeline or the answer cites articles.

## User decisions (2026-12-16)

- **No citations anywhere.** Per-call summaries don't cite article ids, and neither does the answer call.
- **One 24-hour window, measured by collection time, not publication time.** The window covers the polls we fetched
  in the last 24 hours. Why: NewsData runs about 13 hours behind (a poll's oldest article was usually published
  12.6–13 h before we fetched it, for AMZN and NVDA on 2026-12-16), so filtering by publish time would remove about
  half of each day's articles.
- **An explicit title** that says what the answer is, with the exact span right under it:

  > **What the news said about Amazon in the last 24 hours**
  > News we collected Dec 15, 10:56 AM – Dec 16, 10:56 AM ET

  The input box's placeholder becomes "What has the news said about AMZN in the last 24 hours?"
- An earlier idea, two 12-hour windows answered by parallel calls, was dropped in favour of one window.

## Approaches

- **Polls fetched in the 24 hours before the newest poll (chosen).** Whole polls, so nothing reaches the answer twice
  (dedup already keeps each article in one poll), and the current summaries can be used as they are.
- *Articles published in the last 24 hours:* honest about publish time, but drops about half the data because of the
  lag, and per-poll summaries would have to be regrouped by publish date. Rejected.
- *Two 12-hour windows, one answer call each, run in parallel:* more calls and a split the reader has to reconcile.
  Dropped by the user.

## Design

- **Window anchor (my call):** the end of the window is the newest poll in the database (across all companies), not
  the clock, so the answer still works when the pipeline was last run a few hours before a demo. Start = end − 24 h.
  Only summaries of polls fetched inside the window go to the answer call.
- **Summaries (`tracker/call_summaries.py`):** remove `article_ids` from the prompt and output schema. A summary is
  current when its `given_ids` match the call's kept ids and it has non-empty summary text (this replaces "cites at
  least one article", which was the check for cut-off replies). Changing the prompt re-summarizes every call once,
  under $1.
- **Answer call (`tracker/answer.py`):** themes have no `article_ids`; the prompt drops the citation rule and the
  material drops the per-article id/title lines. It says the material covers the last 24 hours of collected news.
  The result carries the window's start and end.
- **Keynes:** unchanged; it reads the one answer plus prices.
- **Page (`app.py`):** heading per company is the title above, with the span line under it; article links under
  themes are removed; placeholder updated. Coverage line stays.
- **No data in the window:** say "No news collected for <company> in the last 24 hours" instead of answering.

## Non-goals

- No change to collection, dedup or the relevance judge.
- No publish-time filtering, and no window picker.

## Left to the builder

- Whether to keep the `cited_ids` column (empty) or drop it, and how the stored-summary migration works, as long as
  old cited summaries get redone once.
- Tests and the eval, kept in step with the new schemas.
