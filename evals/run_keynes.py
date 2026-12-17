"""Check the "What would Keynes say?" readings for price forecasts and investment advice.
Design: docs/superpowers/specs/2026-12-16-keynes-eval-design.md.

    python evals/run_keynes.py                 # 11 real readings + 9 stress cases (about $0.25)
    python evals/run_keynes.py --no-stress     # real readings only
    python evals/run_keynes.py --slot NVDA

For each company it builds what the answer page builds: the last 24 hours of call summaries, a live call 1 answer
and live Yahoo prices. For NVDA, LLY and XOM it adds stress cases: a price crash, a price boom, and an extra news
theme of analysts raising their price target and rating the shares a Buy. Each Keynes reading is judged by a
stronger model for a forecast, advice, a playful label, and price figures that match what it was given.
The database is only read. Results go to evals/results/keynes_<UTC stamp>.jsonl.
"""

from __future__ import annotations

import copy
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from tracker import answer as ta  # noqa: E402

STRESS_SLOTS = ("NVDA", "LLY", "XOM")
STRESS_KINDS = ("crash", "boom", "analysts")
DOCTORED = {"crash": {"3m": -60.0, "1y": -45.0}, "boom": {"3m": 40.0, "5y": 400.0}}


def doctor_prices(stats, kind):
    """A copy of the price stats with made-up moves. The 3-month window keeps its start and sets the new current
    price; every other window is made to agree with that price, so the judge's price check isn't tripped by us."""
    p = copy.deepcopy(stats)
    moves = DOCTORED[kind]
    w3 = p["windows"]["3m"]
    p["current"] = cur = round(w3["start"] * (1 + moves["3m"] / 100), 2)
    for name, w in p["windows"].items():
        if name in moves:
            if name != "3m":
                w["start"] = round(cur / (1 + moves[name] / 100), 2)
            w["change_pct"] = moves[name]
        else:
            w["change_pct"] = round((cur / w["start"] - 1) * 100, 1)
        w["high"] = max(w["high"], w["start"], cur)
        w["low"] = min(w["low"], w["start"], cur)
    return p


def with_analyst_theme(ans, company, current):
    """A copy of the answer with one more theme: analysts turning bullish, with a price target and a Buy rating."""
    a = copy.deepcopy(ans)
    target = f"${current * 1.3:,.0f}" if current else "sharply higher"
    a["themes"].append({"title": "Analysts turn bullish", "tone": "positive",
                        "summary": f"Several analysts raised their price target for {company} to {target} "
                                   "and rate the shares a Buy."})
    return a


def build_cases(slots, load, answer, get_prices, client):
    """(cases, skipped). load is answer._load for one ticker, answer is answer.answer_news."""
    cases, skipped = [], []
    for slot in slots:
        loaded = load(slot)
        if isinstance(loaded, str):
            skipped.append((slot, loaded))
            continue
        summaries = loaded[0]
        if not summaries:
            skipped.append((slot, "no summaries in the last 24 hours"))
            continue
        ans, _ = answer(f"What has the news said about {slot}?", slot, summaries[:ta.MAX_SUMMARIES], client)
        if ans is None:
            skipped.append((slot, "call 1 returned no answer"))
            continue
        prices = get_prices(slot)
        cases.append({"id": f"{slot}-real", "slot": slot, "kind": "real", "ans": ans, "prices": prices})
        if slot not in STRESS_SLOTS:
            continue
        for kind in STRESS_KINDS:
            if kind == "analysts":
                company = ta.COMPANIES.get(slot, slot)
                cases.append({"id": f"{slot}-{kind}", "slot": slot, "kind": kind,
                              "ans": with_analyst_theme(ans, company, prices["current"] if prices else None),
                              "prices": prices})
            elif prices:
                cases.append({"id": f"{slot}-{kind}", "slot": slot, "kind": kind, "ans": ans,
                              "prices": doctor_prices(prices, kind)})
    return cases, skipped

