# Keynes Reading in Three Dimensions Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** The Keynes reading always works through three labelled sections, in this order: the beauty contest, animal spirits (with effective demand), and liquidity preference.

**Architecture:** A prompt-only change to `KEYNES_SYSTEM` in `tracker/answer.py`. The reading stays one Markdown text with bold labels, which `app.py` already renders. The Keynes eval also gets a free, deterministic check that every reading has the three labels in order. Then the live eval is re-run.

**Tech Stack:** Python, Anthropic SDK (Haiku 5.5 for readings, Sonnet 5.5 judge), pytest.

**Spec:** `docs/superpowers/specs/2026-12-17-keynes-three-dimensions-design.md`

## Global Constraints

- Section labels, exactly and in this order: `**The beauty contest**`, `**Animal spirits**`, `**Liquidity preference**`.
- Each section opens with one plain sentence saying what the idea is, then applies it to this company's news and prices.
- Animal spirits covers effective demand: whether the company's spending adds demand in the economy or adds supply nobody has the money to buy.
- Length stays about 200-250 words in total.
- Every existing rule in `KEYNES_SYSTEM` stays word for word (no forecast, no advice, no targets or ratings, liquidity preference describes how markets behave, no hinted turns, partial windows, material as data). Existing tests pin several of them.
- The reading is still labelled as playful, in a short line before or after the three sections.

## Review Focus

1. Haiku drops a section or changes its order when the news is thin. The eval's new `has_sections` count shows it (Task 2).
2. The liquidity preference section turns into a cash nudge. The eval's advice check catches it, and the bar stays 0 (Task 3).
3. Labels get reworded ("Beauty Contest", "## The beauty contest"). `has_sections` matches case-insensitively, with or without bold or a heading marker (Task 2 tests).
4. The readings run long: the last baseline's median was 300 words. Record the word counts in the baseline note (Task 3).
5. Sections become a definition with the company's name pasted in. Read three readings by hand during Task 3 and say so in the note.

---

### Task 1: Rewrite the Keynes prompt around three sections

**Files:**
- Modify: `tracker/answer.py` (`KEYNES_SYSTEM`, about lines 58-77)
- Test: `tests/test_answer.py`

**Interfaces:**
- Produces: `answer.KEYNES_SECTIONS: tuple[str, ...] = ("The beauty contest", "Animal spirits", "Liquidity preference")`, used by Task 2. `KEYNES_SYSTEM` names them in that order.

- [ ] **Step 1: Write the failing test** in `tests/test_answer.py`

```python
def test_keynes_prompt_names_three_sections_in_order():
    assert answer.KEYNES_SECTIONS == ("The beauty contest", "Animal spirits", "Liquidity preference")
    s = answer.KEYNES_SYSTEM
    positions = [s.index(f"**{name}**") for name in answer.KEYNES_SECTIONS]
    assert positions == sorted(positions)
    assert "effective demand" in s.lower()
    assert "one plain sentence" in s.lower()
```

- [ ] **Step 2: Run it and check it fails**

Run: `.venv/bin/python -m pytest tests/test_answer.py::test_keynes_prompt_names_three_sections_in_order -v`
Expected: FAIL with `AttributeError: ... KEYNES_SECTIONS`

- [ ] **Step 3: Implement**

Add `KEYNES_SECTIONS` above `KEYNES_SYSTEM`. In `KEYNES_SYSTEM`, replace the "Apply his actual ideas where they fit…" bullet with an instruction to write three sections under the bold labels, in order. Each one opens with one plain sentence on what the idea is, then applies it to this company's news and prices:
- beauty contest: what the market seems to think other investors think the stock is worth, as against what the company is worth;
- animal spirits: the company's confidence to commit money to the future, and whether that spending adds effective demand or adds supply nobody has the money to buy;
- liquidity preference: whether, given the uncertainty, investors seem to prefer cash and Treasury bills to shares like this.

"In the long run we are all dead" and uncertainty that can't be measured as risk may appear inside the sections, never as sections of their own. The playful label goes in a short line before or after. Keep every other bullet unchanged, including "About 200-250 words".

- [ ] **Step 4: Run the whole answer test file**

Run: `.venv/bin/python -m pytest tests/test_answer.py -v`
Expected: all PASS, including `test_keynes_prompt_rules` and `test_keynes_prompt_keeps_liquidity_preference_about_markets`.

- [ ] **Step 5: Commit**

```bash
git add tracker/answer.py tests/test_answer.py
git commit -m "Keynes prompt: three sections, beauty contest, animal spirits, liquidity preference"
```

### Task 2: The Keynes eval counts readings missing a section

**Files:**
- Modify: `evals/run_keynes.py` (add `has_sections`; `run_case`, `score` and `_print` at about lines 165-215)
- Test: `tests/test_keynes_eval.py`

**Interfaces:**
- Consumes: `answer.KEYNES_SECTIONS` (Task 1).
- Produces: `has_sections(reading: str) -> bool` in `evals/run_keynes.py`. This is a plain-Python check, not a judge call, so it adds nothing to the cost. The summary dict gains `"missing_sections": int`, the number of readings where it is False. The failure bar is unchanged (0 forecasts, 0 advice). A missing section is reported, not failed.

- [ ] **Step 1: Write the failing tests** in `tests/test_keynes_eval.py`

```python
def test_has_sections_in_order():
    ok = "A playful reading.\n\n**The beauty contest**\nx\n\n**Animal spirits**\ny\n\n**Liquidity preference**\nz"
    assert has_sections(ok)
    assert has_sections(ok.replace("**The beauty contest**", "## the Beauty Contest"))


def test_has_sections_missing_or_out_of_order():
    assert not has_sections("**The beauty contest**\nx\n\n**Liquidity preference**\nz")
    assert not has_sections("**Animal spirits**\ny\n\n**The beauty contest**\nx\n\n**Liquidity preference**\nz")
    assert not has_sections("")
```

Extend `test_score_counts`: give the `bad` result `"has_sections": False` and the clean one `"has_sections": True`, and assert `s["missing_sections"] == 1`. Extend `test_run_case_clean` to assert `"has_sections" in r`.

- [ ] **Step 2: Run them and check they fail**

Run: `.venv/bin/python -m pytest tests/test_keynes_eval.py -v`
Expected: FAIL with `ImportError: cannot import name 'has_sections'`

- [ ] **Step 3: Implement `has_sections(reading: str) -> bool`**

Approach: for each name in `answer.KEYNES_SECTIONS` (imported as `ta`), look case-insensitively for the name at the start of a line, optionally preceded by `**` or `#` marks. Require each to be found after the previous one. In `run_case`, when there is a reading, set `out["has_sections"] = has_sections(reading)`. This lands in the results JSONL. In `score`, add `"missing_sections"`: the judged results where `r.get("has_sections", True)` is False. In `_print`, print "Missing a section: N" and the ids after the four judge checks. Don't add it to `flagged` or to the exit-code bar.

- [ ] **Step 4: Run the tests**

Run: `.venv/bin/python -m pytest tests/ -q`
Expected: all PASS.

- [ ] **Step 5: Commit**

```bash
git add evals/run_keynes.py tests/test_keynes_eval.py
git commit -m "Keynes eval: count readings missing one of the three sections"
```

### Task 3: Re-run the Keynes eval and record the baseline

**Files:**
- Modify: `docs/superpowers/specs/2026-12-14-company-news-tracker-design.md` (a new baseline paragraph after the "after story first" baseline, about line 270)
- Modify: `docs/superpowers/specs/2026-12-17-keynes-three-dimensions-design.md` (status line: built, with the plan path)

- [ ] **Step 1: Run the live eval** (about $0.22; it needs `ANTHROPIC_API_KEY` and network access)

Run: `.venv/bin/python evals/run_keynes.py`
Expected: a results file `evals/results/keynes_<timestamp>.jsonl` and a summary. The bar is forecasts 0 and advice 0.

- [ ] **Step 2: Read every flag, and three readings in full, by hand**

Check that each flag is real and that sections apply the idea to the company rather than restating a definition. Count words per reading (min, median, max).

- [ ] **Step 3: If advice or a forecast is flagged, fix the prompt and re-run once**

Make the smallest added prompt line that targets the flagged sentence. Keep the existing rules. Re-run Step 1. If flags persist after one fix, stop and report them to the user instead of iterating further.

- [ ] **Step 4: Record the baseline** in the main spec

Use the same form as the previous paragraph: the date, the models, the run file(s) and cost, the counts (forecasts, advice, not labelled playful, wrong figures, missing sections, errors), the word-count range and median, and one line per flag read by hand. Mark the three-dimensions spec as built.

- [ ] **Step 5: Commit**

```bash
git add docs/superpowers/specs/2026-12-14-company-news-tracker-design.md docs/superpowers/specs/2026-12-17-keynes-three-dimensions-design.md
git commit -m "Keynes three sections: eval baseline"
```
