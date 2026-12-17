# Broader Search Phrasings Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Widen the title searches for GE, Exxon, Lilly, Berkshire and NextEra so the collector finds more distinct articles, without changing how collection works.

**Architecture:** Only the `q_in_title` strings in `COMPANIES` in `fetch.py` change. A new offline test checks every OR search quotes its multi-word names. Docs record the probe results.

**Tech Stack:** Python 3.9+ standard library (`fetch.py`), pytest.

**Spec:** `docs/superpowers/specs/2026-12-17-search-phrasings-design.md`

## Global Constraints

- Same round-robin, same 2 calls per tick, same /news and /market alternation, same `SHARED_FILTERS`, titles only (`q_in_title`).
- Linde, Welltower, Nvidia, Alphabet, Amazon and Walmart searches unchanged.
- Never touch `data/raw/` or `data/probes/`.

## Review Focus

1. A multi-word name inside an OR search left unquoted: NewsData splits it into separate words (`Darren Woods` matched any "Darren"). Pinned by `test_or_searches_quote_multiword_names` in Task 1.
2. `&` in `"Florida Power & Light"`: must reach the API URL-encoded (`%26`), not as a parameter separator. `urllib.parse.urlencode` handles it, and the probe used the same call and got 8 results; Task 1's test asserts the encoded form.
3. The rotation-mismatch check in `fetch.py` compares slots and endpoints, not searches, so new searches must not trigger it. Covered by the dry run in Task 2.

---

### Task 1: New searches in fetch.py, with a quoting test

**Files:**
- Modify: `fetch.py:46-70` (probe notes and `COMPANIES`)
- Create: `tests/test_fetch_queries.py`

**Interfaces:**
- Consumes: `fetch.COMPANIES` (list of dicts with `slot` and `params["q_in_title"]`).
- Produces: nothing new.

- [ ] **Step 1: Write the failing tests** in `tests/test_fetch_queries.py` (same `sys.path` header as `tests/test_credit_wait.py`):

```python
EXPECTED = {
    "GE": '"GE Aerospace" OR "CFM International" OR "CFM LEAP" OR GE9X OR GEnx',
    "XOM": 'ExxonMobil OR Exxon OR "Darren Woods" OR Stabroek',
    "LLY": '"Eli Lilly" OR Zepbound OR Mounjaro OR orforglipron',
    "BRK.B": "Berkshire",
    "NEE": 'NextEra OR "Florida Power & Light"',
    "NVDA": "Nvidia", "GOOGL": "Alphabet OR Google", "AMZN": "Amazon OR AWS",
    "WMT": "Walmart", "LIN": "Linde", "WELL": "Welltower",
}

def test_searches_match_spec():
    assert {c["slot"]: c["params"]["q_in_title"] for c in fetch.COMPANIES} == EXPECTED

def test_or_searches_quote_multiword_names():
    # every OR term with a space must be wrapped in double quotes
    for c in fetch.COMPANIES:
        q = c["params"]["q_in_title"]
        if " OR " in q:
            for term in q.split(" OR "):
                assert " " not in term or (term.startswith('"') and term.endswith('"')), (c["slot"], term)

def test_ampersand_is_url_encoded():
    nee = next(c for c in fetch.COMPANIES if c["slot"] == "NEE")
    assert "Power+%26+Light" in urllib.parse.urlencode(nee["params"])
```

- [ ] **Step 2: Run** `.venv/bin/python -m pytest tests/test_fetch_queries.py -v`. Expected: `test_searches_match_spec` FAILS (old searches); the other two pass.

- [ ] **Step 3: Change the five `q_in_title` values** in `COMPANIES` to the spec's "After" column, and add to the probe-notes comment above it: the 2026-12-17 probe (13 credits), that OR searches need quoted multi-word names, and that `Lilly`, `Buffett OR "Greg Abel"`, `industrial gases` and `senior housing` were tried and not used (one line each, with the reason from the spec).

- [ ] **Step 4: Run** `.venv/bin/python -m pytest tests/test_fetch_queries.py -v`. Expected: 3 PASS.

### Task 2: Docs, checks, commit

**Files:**
- Modify: `docs/superpowers/specs/2026-12-14-company-news-tracker-design.md` (add a bullet after "Quotes dropped", line 83)
- Modify: `CLAUDE.md` (design-docs list)
- Modify: `docs/superpowers/specs/2026-12-17-search-phrasings-design.md` (Status: Built)

- [ ] **Step 1: Main spec.** Add a bullet "**Broader searches for quiet companies (user decision, 2026-12-17)**": the five new searches, one sentence on why (85-93% repeats), a link to the new spec. In the "Quotes dropped" bullet, note that the Buffett/Lilly/drug-name gap is now partly addressed (see the new bullet).
- [ ] **Step 2: CLAUDE.md.** Add the spec and this plan to "Where the design docs live", one line each, in the style of the others.
- [ ] **Step 3: Dry run.** `python3 fetch.py --dry-run`. Expected: prints the next 2 companies with their new `q_in_title`, no WARNING line, no files written (check `git status` shows no change under `data/`; `data/` is gitignored, so also check `ls data/raw/$(date -u +%F) | tail -1` is unchanged).
- [ ] **Step 4: Full suite.** `.venv/bin/python -m pytest -q`. Expected: all pass.
- [ ] **Step 5: Commit.**

```bash
git add fetch.py tests/test_fetch_queries.py CLAUDE.md docs/superpowers/specs/2026-12-14-company-news-tracker-design.md docs/superpowers/specs/2026-12-17-search-phrasings-design.md docs/superpowers/plans/2026-12-17-search-phrasings.md
git commit -m "Broader title searches for GE, Exxon, Lilly, Berkshire and NextEra"
```
