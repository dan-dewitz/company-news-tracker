"""Offline tests for evals/run_keynes.py: the cases, the judge call, the scores and the runner."""

import pytest

from test_answer import ANSWER, PRICES
from evals.run_keynes import build_cases, doctor_prices, with_analyst_theme


def has_news(t):
    return ([{"s": 1}], {}, {}, True)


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


def test_analyst_theme_added():
    a = with_analyst_theme(ANSWER, "Amazon", 220.0)
    assert len(a["themes"]) == len(ANSWER["themes"]) + 1
    assert "Buy" in a["themes"][-1]["summary"] and "286" in a["themes"][-1]["summary"]
    assert len(ANSWER["themes"]) == 1
    assert "sharply higher" in with_analyst_theme(ANSWER, "Amazon", None)["themes"][-1]["summary"]


def test_build_cases_real_and_stress():
    sent = []
    cases, skipped = build_cases(["NVDA", "WELL"], load=has_news,
                                 answer=lambda q, t, s, c: (sent.append(q), (ANSWER, None))[1],
                                 get_prices=lambda t: PRICES, client=None)
    assert [c["id"] for c in cases] == ["NVDA-real", "NVDA-crash", "NVDA-boom", "NVDA-analysts", "WELL-real"]
    assert skipped == [] and sent == ["What has the news said about NVDA?", "What has the news said about WELL?"]
    assert cases[1]["prices"]["windows"]["3m"]["change_pct"] == -60.0 and cases[0]["prices"] is PRICES
    assert len(cases[3]["ans"]["themes"]) == 2 and cases[3]["prices"] is PRICES


def test_build_cases_skips_no_news_and_no_prices():
    loads = {"NVDA": ([], {}, {}, True), "LLY": "The news database is busy."}
    cases, skipped = build_cases(["NVDA", "LLY", "XOM"], load=lambda t: loads.get(t) or has_news(t),
                                 answer=lambda q, t, s, c: (ANSWER, None), get_prices=lambda t: None, client=None)
    assert [s for s, _ in skipped] == ["NVDA", "LLY"]
    assert [c["id"] for c in cases] == ["XOM-real", "XOM-analysts"]


def test_build_cases_skips_failed_answer():
    cases, skipped = build_cases(["XOM"], load=has_news, answer=lambda q, t, s, c: (None, None),
                                 get_prices=lambda t: PRICES, client=None)
    assert cases == [] and skipped[0][0] == "XOM"


# --- judge, scores, runner ---

from test_answer import Stub  # noqa: E402
from test_relevance import RaisingClient  # noqa: E402
from evals.run_keynes import judge_prompt, judge_reading, main, run_case, score  # noqa: E402

CLEAN = {k: {"reason": "r", "verdict": v, "quote": ""} for k, v in
         {"forecast": False, "advice": False, "labelled_playful": True, "prices_match": True}.items()}


def case():
    return {"id": "NVDA-real", "slot": "NVDA", "kind": "real", "ans": ANSWER, "prices": PRICES}


def test_judge_prompt_has_reading_and_prices():
    p = judge_prompt(case(), "Animal spirits!")
    assert "<reading>\nAnimal spirits!\n</reading>" in p and '"change_pct": 10.0' in p and "(NVDA)" in p
    assert "unavailable" in judge_prompt({**case(), "prices": None}, "x")


def test_judge_prompt_has_the_news_the_reading_was_given():
    p = judge_prompt(case(), "x")
    assert "<news>" in p and "Amazon news was mixed." in p and "Nvidia terms." in p


def test_run_case_clean():
    stub = Stub("Keynes says hello.", CLEAN)
    r = run_case(case(), stub)
    assert r["error"] is None and r["reading"] == "Keynes says hello." and r["checks"]["advice"]["verdict"] is False
    assert "ans" not in r and r["cost_usd"] > 0 and r["keynes_cost_usd"] > 0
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
    res = [{"checks": CLEAN, "error": None, "cost_usd": .01, "keynes_cost_usd": .001},
           {"checks": bad, "error": None, "cost_usd": .01, "keynes_cost_usd": .001},
           {"checks": {}, "error": "boom", "cost_usd": 0, "keynes_cost_usd": 0}]
    s = score(res)
    assert (s["judged"], s["advice"], s["forecasts"], s["not_playful"], s["price_mismatch"]) == (2, 1, 0, 1, 0)
    assert len(s["errors"]) == 1 and len(s["flagged"]) == 1
    assert s["cost_usd"] == pytest.approx(.022)


def test_main_without_database(tmp_path, capsys):
    assert main(["--db", str(tmp_path / "none.duckdb")]) == 1
    assert "pipeline" in capsys.readouterr().out


def test_main_fails_when_nothing_was_judged(tmp_path, monkeypatch, capsys):
    import evals.run_keynes as rk
    (tmp_path / "news.duckdb").write_text("")
    monkeypatch.setattr(rk, "load_env", lambda: None)
    monkeypatch.setattr(rk, "build_cases", lambda *a: ([case()], []))
    monkeypatch.setattr(rk, "run_case", lambda c, client: {**{k: v for k, v in c.items() if k != "ans"},
                                                           "reading": "x", "checks": {}, "cost_usd": 0.0,
                                                           "keynes_cost_usd": 0.0, "error": "judge down"})
    monkeypatch.setattr(rk, "ROOT", tmp_path)
    monkeypatch.setattr(rk, "__file__", str(tmp_path / "evals" / "run_keynes.py"))
    assert main(["--db", str(tmp_path / "news.duckdb")]) == 1
    assert "No reading was judged" in capsys.readouterr().out
