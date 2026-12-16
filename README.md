# Company news tracker

Collects news about 11 companies from NewsData.io (free plan) every 15 minutes, stores it, and answers
"What has the news said about <TICKER>?".

*This README is being written as the project goes. How to run it and the steps followed come later; decisions
are recorded here as they're made.*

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
