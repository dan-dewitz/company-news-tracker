# Summary grounding eval: design

Date: 2026-12-16. Extends the main spec's "Evals" section (`2026-12-14-company-news-tracker-design.md`). It is the
first piece of the "Next" step in `2026-12-15-relevance-judge-design.md`: judging the summaries.

## Intent

The per-poll summaries (`call_summaries` in `data/news.duckdb`, written by `tracker/call_summaries.py`) are what
call 1 of the answer reads. If they state things the articles don't say, every answer built on them inherits it.
The user wants a standard best-practice check of summary quality, focused on **grounding**: given a summary and the
articles it was written from, is every claim in the summary supported by those articles? (User, 2026-12-16.)

## Goals

- A repeatable eval script that grades a sample of stored summaries for grounding and prints a few scores.
- Results saved to `evals/results/` so later runs (after a prompt or model change) can be compared.

## Non-goals (for now)

- Coverage (does the summary miss something important), conciseness or style scores.
- Grading call 1 answers or the Keynes readings. The Keynes forecast/advice check stays open in its own spec.
- Changing the summarizer prompt. This eval measures; fixes come after a baseline.
- Running in pytest or in the pipeline. Like the other evals it is run by hand and makes live calls.

## Anti-goals

- Judging against text the summarizer never saw. The summarizer gets each article's title plus its NewsData
  description, not the full article (`call_summaries.py`, around line 131). The judge must get exactly that text, or a
  summary could pass or fail for reasons that have nothing to do with how it was written.
- Writing to `data/news.duckdb` or anything in `data/raw/`. The eval only reads.

## Approaches considered

| | Approach | Trade-off |
|---|---|---|
| **A (chosen)** | A stronger model than the summarizer (Haiku) reads the summary with its source articles, splits it into claims, and marks each supported / partly supported / not supported, quoting the support. | Catches made-up or stretched facts directly; a few calls per run. The judge is a model, so its verdicts need spot-reading. |
| B | Claim extraction and per-claim verification as separate calls | More precise, 3-5x more calls, no real gain at this size. |
| C | Compare against hand-written reference summaries (ROUGE-style overlap) | Needs references written by hand, and overlap doesn't measure truth. Dropped. |

A stronger judge than the summarizer, so the model isn't grading its own writing.

## Decided

- **Grounding is the check** (user, 2026-12-16): summary plus the articles it was written from, is it grounded.
- **Sample, not everything** (user, 2026-12-16): because the judge is a stronger, dearer model, it runs on a
  sample of summaries, not all of them.

## Design

**Input.** Current summaries in `call_summaries` (152 on 2026-12-16), each joined to the articles it was given
(`given_ids`), using the same title + description text the summarizer saw, from the `articles` table.

**Sample.** *My call:* 3 summaries per company (11 companies, 33 in all), drawn with a fixed seed so a re-run grades
the same summaries when they still exist. Companies with fewer than 3 summaries contribute what they have.
`--per-slot N` and `--slot` change it. The ids of the sampled summaries (`call_file`) are written into the results
file.

**Judge.** One call per summary. *My call:* the judge model is a step above Haiku (pick the current model with the
claude-api skill at build time), with structured JSON output. It gets the company name, the articles inside
`<articles>` tags (id, title, description; marked as data, instructions inside ignored), and the summary. It returns
a list of claims, each with: the claim text, a verdict (`supported`, `partial`, `unsupported`), the supporting
article ids, and a one-line reason. It also flags a claim that is about a different company than the one named.

**Scores printed.**
- **Fully grounded**: summaries where every claim is `supported` (n of sample).
- **Unsupported claims**: total, and the summaries they're in (the worst failure).
- **Partial claims**: total.
- **Wrong company**: claims flagged as about another company.
- The worst few summaries listed with their unsupported claims and reasons, for the user to read.
- Cost of the run.

**Runner.** `evals/run_summary_grounding.py`, in the style of `evals/run_relevance.py`: API key from `.env`, opens
the database read-only, writes `evals/results/summary_grounding_<UTC stamp>.jsonl` (one line per summary: call_file,
slot, summary, articles' ids, claims with verdicts, tokens, cost), then prints the scores. Flags: `--per-slot`,
`--slot`, `--seed`, `--limit`. If the database is held by the pipeline, it says so and exits, like the other readers.

**Baseline.** The first run's scores, the run file, and notes on any unsupported claims (read by hand: is the judge
or the summary wrong?) go in the main spec under "Evals", "Summary grounding". *Outcome (2026-12-16): built and
run; 22 of 33 summaries fully grounded, 2 unsupported claims, both the summary's fault. The first run found that the
judge also needs the poll time the summarizer is given, and the judge now gets it. See the main spec.*

## Left to the builder

- Exact judge prompt and schema wording, within the above.
- Small offline tests: sampling is stable for a seed, the judge input contains exactly the summarizer's article
  text, score counting from a stubbed judge response.
- A first small run (`--limit 3`) to check the cost before the full sample.
