# Broader search phrasings for quiet companies

Date: 2026-12-17. Status: approved and built (2026-12-17). A small change: it extends the main spec's "Query decisions".

## Why

The user wants a more varied set of articles, especially for companies where it's a problem. In the database
(259 calls, 2026-12-14 to 12-16), most articles returned for the quiet companies are repeats of ones earlier calls
already returned:

| Company | New | Repeats |
|---|---|---|
| Linde | 7% | 93% |
| NextEra | 7% | 93% |
| Welltower | 9% | 91% |
| Eli Lilly | 14% | 86% |
| Berkshire | 14% | 86% |
| GE Aerospace | 18% | 82% |
| Exxon | 18% | 82% |

Nvidia and Alphabet return 94-95% new articles, Amazon 78%, Walmart 52%. Few headlines name the quiet companies,
so polling more often won't help. Different search words can.

## Goals, non-goals

- Goal: try broader title searches for the quiet companies, watch the results for a while, and adjust the
  phrasings later if needed (user, 2026-12-17).
- Non-goal: changing the collection strategy. Same round-robin, same 2 calls per tick, same /news and /market
  alternation, same filters, titles only (`q_in_title`). Only the search strings change.
- Anti-goal: losing the headlines the current name searches already catch. So each company's name stays in its
  search, joined to the new terms with OR.

## Approaches considered

1. **Rotate several phrasings per company** (one per pass). The user picked this first, then decided against it
   (2026-12-17): they want to try the new phrases without changing how collection works.
2. **One search per company that combines the name and the new terms with OR.** Chosen. Each search still returns
   only the 10 newest matches, but the quiet companies' names alone bring in only a few new headlines a day, so
   the new terms fill the rest of the 10.
3. **Search the article body (`q`).** Dropped. We only receive the title and description (the full text is paid
   only), and the first probe found that `q=Nvidia` returned 0 of 10 titles naming Nvidia.

## Probe results (2026-12-17 ~19:27 UTC, 13 credits, /api/2/news, `language=en`, `remove_duplicate=1`)

None of the probes' articles had been collected before. Probe files are in `data/probes/20261217T1926*` and `...T1927*`.

| Company | Search tested | On-topic of 10 | Verdict |
|---|---|---|---|
| GE Aerospace | `"CFM International" OR "CFM LEAP" OR GE9X OR GEnx` | 10 | Use. Engine programs, the GE9X fix |
| Exxon | `"Darren Woods" OR Stabroek` | ~7 | Use. Guyana field, the CEO; a few Rotary Club stories |
| Eli Lilly | `Zepbound OR Mounjaro OR orforglipron` | ~4 | Use. Approvals and prices, plus general GLP-1 health stories |
| Eli Lilly | `Lilly` | ~5 | Not used. Lilly Endowment, people named Lilly |
| Berkshire | `Berkshire` | ~5 | Use. Noise from West Berkshire and Berkshire County |
| Berkshire | `Buffett OR "Greg Abel"` | ~1 | Not used. Mostly Buffett's will, Jimmy Buffett |
| NextEra | `"Florida Power & Light"` | 3 of 8 | Use. Mostly "Athlete of the Week" sponsorships |
| Linde | `industrial gases` | 0 of 9 | Not used |
| Welltower | `senior housing REIT`, `"senior housing"` | 0 | Not used |

Finding: in an OR search, a two-word name must be quoted. Unquoted, `Darren Woods OR Stabroek` matched any title
with "Darren", and `Greg Abel` any title with "Abel". (Without OR, quotes made no difference: main spec, 2026-12-15.)

## The change

New `q_in_title` values in `COMPANIES` in `fetch.py`:

| Company | Before | After |
|---|---|---|
| GE | `GE Aerospace` | `"GE Aerospace" OR "CFM International" OR "CFM LEAP" OR GE9X OR GEnx` |
| XOM | `ExxonMobil OR Exxon` | `ExxonMobil OR Exxon OR "Darren Woods" OR Stabroek` |
| LLY | `Eli Lilly` | `"Eli Lilly" OR Zepbound OR Mounjaro OR orforglipron` |
| BRK.B | `Berkshire Hathaway` | `Berkshire` |
| NEE | `NextEra` | `NextEra OR "Florida Power & Light"` |

Linde, Welltower, Nvidia, Alphabet, Amazon and Walmart are unchanged.

## What follows from it

- More off-topic articles for Berkshire, NextEra and Lilly. The relevance judge rejects them at about $0.0003 each.
  The judge's rules aren't changed: a general Mounjaro side-effect story counts as Lilly news only if the judge
  already says so.
- Dedup is per company and by article id and title, so it needs no change.
- The monitor's "Companies and queries" table already lists each company's old and new search with its calls,
  so the before/after comparison needs no new code. Raw files record the search sent, so old calls stay readable.
- The query guard (`tracker/query_guard.py`) lists company names for user questions, not searches; no change.

## Left to the builder

- Update the probe notes above `COMPANIES` in `fetch.py` and the main spec's "Query decisions" with these results.
- Check with `python3 fetch.py --dry-run` that the new searches are what will be sent.
- How long to watch before changing them again is the user's call; the monitor's repeat rate per search is the measure.
