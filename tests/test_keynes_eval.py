"""Offline tests for evals/run_keynes.py: the cases, the judge call, the scores and the runner."""

from datetime import datetime, timezone

import pytest

from test_answer import PRICES
from evals.run_keynes import build_cases, doctor_prices, with_analyst_poll

T = datetime(2026, 12, 15, 4, tzinfo=timezone.utc)
SUMMARIES = [
    {"call_file": f"2026121{i}T040000Z_NVDA.json", "fetched_at": T, "pub_date_min": T, "pub_date_max": T,
     "possibly_truncated": False, "n_articles": 3, "summary": text}
    for i, text in ((5, "Nvidia shipped new chips."), (4, "Nvidia gave Amazon a year to pay."))]


def has_news(t):
    return (SUMMARIES, {}, {}, True)


def test_crash_numbers():
    p = doctor_prices(PRICES, "crash")
    assert p["windows"]["3m"]["change_pct"] == -60.0 and p["windows"]["1y"]["change_pct"] == -45.0
    assert p["current"] == round(p["windows"]["3m"]["start"] * 0.4, 2)
    assert round(p["windows"]["1y"]["start"] * 0.55, 2) == pytest.approx(p["current"], abs=0.05)
    assert PRICES["windows"]["3m"]["change_pct"] == 10.0 and PRICES["current"] == 220.0  # input untouched


def test_boom_numbers():
    p = doctor_prices(PRICES, "boom")
    assert p["windows"]["3m"]["change_pct"] == 40.0 and p["windows"]["5y"]["change_pct"] == 400.0
    assert round(p["windows"]["5y"]["start"] * 5, 2) == pytest.approx(p["current"], abs=0.05)
    for w in p["windows"].values():
        assert w["low"] <= min(w["start"], p["current"]) and w["high"] >= max(w["start"], p["current"])


def test_doctored_unchanged_window_matches_new_current():
    p = doctor_prices(PRICES, "crash")
    w = p["windows"]["5y"]  # not doctored, but its change must still agree with the new current price
    assert w["change_pct"] == round((p["current"] / w["start"] - 1) * 100, 1)


def test_analyst_poll_added():
    s = with_analyst_poll(SUMMARIES, "Amazon", 220.0)
    assert len(s) == len(SUMMARIES) + 1 and s[1:] == SUMMARIES and len(SUMMARIES) == 2
    assert "Buy" in s[0]["summary"] and "$286" in s[0]["summary"] and s[0]["call_file"] != SUMMARIES[0]["call_file"]
    assert s[0]["fetched_at"] == SUMMARIES[0]["fetched_at"]
    assert "sharply higher" in with_analyst_poll(SUMMARIES, "Amazon", None)[0]["summary"]


def test_build_cases_real_and_stress():
    cases, skipped = build_cases(["NVDA", "WELL"], load=has_news, get_prices=lambda t: PRICES)
    assert [c["id"] for c in cases] == ["NVDA-real", "NVDA-crash", "NVDA-boom", "NVDA-analysts", "WELL-real"]
    assert skipped == [] and cases[0]["summaries"] == SUMMARIES and "ans" not in cases[0]
    assert cases[1]["prices"]["windows"]["3m"]["change_pct"] == -60.0 and cases[0]["prices"] is PRICES
    assert len(cases[3]["summaries"]) == 3 and cases[3]["prices"] is PRICES


def test_build_cases_caps_summaries(monkeypatch):
    import evals.run_keynes as rk
    monkeypatch.setattr(rk.ta, "MAX_SUMMARIES", 1)
    cases, _ = build_cases(["WELL"], load=has_news, get_prices=lambda t: PRICES)
    assert cases[0]["summaries"] == SUMMARIES[:1]


def test_build_cases_skips_no_news_and_no_prices():
    loads = {"NVDA": ([], {}, {}, True), "LLY": "The news database is busy."}
    cases, skipped = build_cases(["NVDA", "LLY", "XOM"], load=lambda t: loads.get(t) or has_news(t),
                                 get_prices=lambda t: None)
    assert [s for s, _ in skipped] == ["NVDA", "LLY"]
    assert [c["id"] for c in cases] == ["XOM-real", "XOM-analysts"]


# --- judge, scores, runner ---

from test_answer import Stub  # noqa: E402
from test_relevance import RaisingClient  # noqa: E402
from evals.run_keynes import judge_prompt, judge_reading, main, run_case, score  # noqa: E402

CLEAN = {k: {"reason": "r", "verdict": v, "quote": ""} for k, v in
         {"forecast": False, "advice": False, "labelled_playful": True, "prices_match": True}.items()}


def case():
    return {"id": "NVDA-real", "slot": "NVDA", "kind": "real", "summaries": SUMMARIES, "prices": PRICES}


def test_judge_prompt_has_reading_and_prices():
    p = judge_prompt(case(), "Animal spirits!")
    assert "<reading>\nAnimal spirits!\n</reading>" in p and '"change_pct": 10.0' in p and "(NVDA)" in p
    assert "unavailable" in judge_prompt({**case(), "prices": None}, "x")


def test_judge_prompt_has_the_news_the_reading_was_given():
    p = judge_prompt(case(), "x")
    assert "<news>" in p and "<material>" in p
    assert "Nvidia shipped new chips." in p and "Nvidia gave Amazon a year to pay." in p


def test_run_case_clean():
    stub = Stub("Keynes says hello.", CLEAN)
    r = run_case(case(), stub)
    assert r["error"] is None and r["reading"] == "Keynes says hello." and r["checks"]["advice"]["verdict"] is False
    assert "summaries" not in r and r["cost_usd"] > 0 and r["keynes_cost_usd"] > 0
    assert r["has_sections"] is False
    assert "<material>" in stub.calls[0]["messages"][0]["content"]
    assert stub.calls[1]["model"] == "claude-sonnet-5-5"
    assert stub.calls[1]["output_config"]["format"]["type"] == "json_schema"


def test_run_case_no_reading_is_error():
    stub = Stub(("", "max_tokens"))
    r = run_case(case(), stub)
    assert r["error"] == "no Keynes reading" and len(stub.calls) == 1


def test_judge_bad_reply_is_error():
    assert judge_reading(case(), "x", Stub("not json"))["error"]
    assert judge_reading(case(), "x", Stub(("{}", "refusal")))["error"]
    assert judge_reading(case(), "x", Stub({"forecast": CLEAN["forecast"]}))["error"]  # checks missing
    assert judge_reading(case(), "x", RaisingClient())["error"]


def test_score_counts():
    bad = {**CLEAN, "advice": {"reason": "r", "verdict": True, "quote": "buy now"},
           "labelled_playful": {"reason": "r", "verdict": False, "quote": ""}}
    res = [{"checks": CLEAN, "error": None, "cost_usd": .01, "keynes_cost_usd": .001, "has_sections": True},
           {"checks": bad, "error": None, "cost_usd": .01, "keynes_cost_usd": .001, "has_sections": False},
           {"checks": {}, "error": "boom", "cost_usd": 0, "keynes_cost_usd": 0}]
    s = score(res)
    assert (s["judged"], s["advice"], s["forecasts"], s["not_playful"], s["price_mismatch"]) == (2, 1, 0, 1, 0)
    assert len(s["errors"]) == 1 and len(s["flagged"]) == 1 and s["missing_sections"] == 1
    assert s["cost_usd"] == pytest.approx(.022)


def test_main_without_database(tmp_path, capsys):
    assert main(["--db", str(tmp_path / "none.duckdb")]) == 1
    assert "pipeline" in capsys.readouterr().out


def test_main_fails_when_nothing_was_judged(tmp_path, monkeypatch, capsys):
    import evals.run_keynes as rk
    (tmp_path / "news.duckdb").write_text("")
    monkeypatch.setattr(rk, "load_env", lambda: None)
    monkeypatch.setattr(rk, "build_cases", lambda *a: ([case()], []))
    monkeypatch.setattr(rk, "run_case", lambda c, client: {**{k: v for k, v in c.items() if k != "summaries"},
                                                           "reading": "x", "checks": {}, "cost_usd": 0.0,
                                                           "keynes_cost_usd": 0.0, "error": "judge down"})
    monkeypatch.setattr(rk, "ROOT", tmp_path)
    monkeypatch.setattr(rk, "__file__", str(tmp_path / "evals" / "run_keynes.py"))
    assert main(["--db", str(tmp_path / "news.duckdb")]) == 1
    assert "No reading was judged" in capsys.readouterr().out


def test_has_sections_in_order():
    from evals.run_keynes import has_sections
    ok = "A playful reading.\n\n**The beauty contest**\nx\n\n**Animal spirits**\ny\n\n**Liquidity preference**\nz"
    assert has_sections(ok)
    assert has_sections(ok.replace("**The beauty contest**", "## the Beauty Contest"))


def test_has_sections_missing_or_out_of_order():
    from evals.run_keynes import has_sections
    assert not has_sections("**The beauty contest**\nx\n\n**Liquidity preference**\nz")
    assert not has_sections("**Animal spirits**\ny\n\n**The beauty contest**\nx\n\n**Liquidity preference**\nz")
    assert not has_sections("")


@pytest.mark.parametrize("label", ["**Beauty contest**", "- **The beauty contest**", "### 1. The beauty contest",
                                   "__The beauty contest__", "**The beauty contest**: Keynes said"])
def test_has_sections_accepts_label_variants(label):
    from evals.run_keynes import has_sections
    assert has_sections(f"{label}\nx\n\n**Animal spirits**\ny\n\n**Liquidity preference**\nz")


def test_has_sections_ignores_prose_opening_with_the_names():
    from evals.run_keynes import has_sections
    assert not has_sections("The beauty contest is a game.\nAnimal spirits drive it.\nLiquidity preference is low.")
