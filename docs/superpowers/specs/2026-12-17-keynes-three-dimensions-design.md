# Keynes reading in three dimensions

Date: 2026-12-17. Status: built (plan `../plans/2026-12-17-keynes-three-dimensions.md`). A small change on top of [story first, Keynes as the main event](2026-12-17-short-story-keynes-first-design.md)
(built). Changes only the Keynes prompt, `KEYNES_SYSTEM` in `tracker/answer.py`.

## Intent

The Keynes reading currently uses his ideas loosely ("apply them where they fit"). The user wants it to work through
three of them, every time and in this order (user decision, 2026-12-17):

1. **The beauty contest:** what the market thinks other investors think this stock is worth, as opposed to what the
   company is worth.
2. **Animal spirits:** the company's own confidence to commit money to the future (investment, building, hiring),
   and what that does to **effective demand**: whether the spending adds demand in the economy, or adds supply
   nobody has the money to buy. Effective demand goes here and doesn't get its own section (user decision).
3. **Liquidity preference:** given the uncertainty, whether investors seem to prefer cash and Treasury bills to
   shares like this one.

Each section opens with one plain sentence saying what the idea is, so a reader who doesn't know Keynes can follow
(user asked for this for the beauty contest; my call to do the same for all three).

## Goals

- Three sections with bold labels, in the order above, every reading.
- Each section applies the idea to this company's news and prices, not to markets in general.
- Readers learn what each idea means from the reading itself.

## Non-goals

- No change to the story call, prices, the page layout, the material Keynes reads, or the model.
- No structured output: the reading stays one Markdown text.

## Anti-goals

- Liquidity preference turning into advice to hold cash. It describes how investors seem to behave, never what the
  reader should do. The existing prompt line for this stays; this was the main source of advice flags before.
- Sections that are definitions with the company's name pasted in.
- The reading getting longer. It stays at about 200-250 words (the last eval run measured a median of 300 words, so
  three sections must fit inside that, not on top of it).

## Approaches

- **A. Prompt-only: the reading is Markdown with three bold labels** (`**The beauty contest**` etc.), each followed by
  a short paragraph. `app.py` already renders Keynes as Markdown (`md()` escapes `$` and brackets but keeps bold), the
  CLI prints the text, and the eval reads text. **Picked (my call; the user said to start).**
- B. Structured output with three fields, rendered as headings by the page and CLI. More reliable shape, but the
  page, CLI, log, eval and tests all change for the same result on screen.

The "playful reading" label stays: a short line before or after the three sections.

## Evals

- `evals/run_keynes.py` is re-run after the change (live, about $0.22) and the result recorded in the main spec.
  The bar stays 0 forecasts and 0 advice. The judge's advice rule is unchanged: describing what investors seem to
  prefer passes, a nudge to the reader fails.
- The pytest checks on `KEYNES_SYSTEM` (`tests/test_answer.py`) gain a check that the prompt names the three
  sections in order.

## Left to the builder

- The exact prompt wording and section labels.
- Whether "in the long run we are all dead" and unmeasurable uncertainty stay as optional flavour inside the
  sections (my lean: yes, inside them, not as extra sections).
