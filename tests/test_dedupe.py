import collection
from conftest import art
from tracker.dedupe import dedupe, normalize_title


def outcomes(raw_dir):
    return [(r["call_file"], r["article_id"], r["outcome"], r["matched_article_id"])
            for r in dedupe(collection.load_records(raw_dir))]


def test_normalize_title():
    assert normalize_title("Nvidia beats estimates - Investor's Business Daily") == "nvidia beats estimates"
    assert normalize_title("Nvidia Beats Estimates!") == "nvidia beats estimates"
    assert normalize_title("Q3: AMZN | Reuters") == "q3 amzn"
    assert normalize_title(None) == "" and normalize_title("—") == ""


def test_repeat_id_in_later_call(raw):
    raw("20261215T010000Z", "NVDA", [art("a1", "One")])
    raw("20261215T020000Z", "NVDA", [art("a1", "One")])
    assert [o[2] for o in outcomes(raw.dir)] == ["kept", "repeat_id"]


def test_repeat_title_different_id(raw):
    raw("20261215T010000Z", "NVDA", [art("a1", "Big news - CNBC")])
    raw("20261215T020000Z", "NVDA", [art("a2", "Big News")])
    assert outcomes(raw.dir)[1][1:] == ("a2", "repeat_title", "a1")


def test_same_title_within_one_call(raw):
    raw("20261215T010000Z", "NVDA", [art("a1", "Same story"), art("a2", "Same Story - Yahoo")])
    assert outcomes(raw.dir)[1][1:] == ("a2", "repeat_title", "a1")


def test_duplicate_flag_wins(raw):
    raw("20261215T010000Z", "NVDA", [art("a1", "One")])
    raw("20261215T020000Z", "NVDA", [art("a1", "One", duplicate=True)])
    assert outcomes(raw.dir)[1][2] == "duplicate_flag"


def test_per_company(raw):
    raw("20261215T010000Z", "NVDA", [art("a1", "Nvidia and Google")])
    raw("20261215T020000Z", "GOOGL", [art("a1", "Nvidia and Google")])
    assert [o[2] for o in outcomes(raw.dir)] == ["kept", "kept"]


def test_empty_title_matches_nothing(raw):
    raw("20261215T010000Z", "NVDA", [art("a1", ""), art("a2", "—")])
    assert [o[2] for o in outcomes(raw.dir)] == ["kept", "kept"]


def test_missing_id_gets_placeholder(raw):
    a = art("x", "Untitled one")
    a["id"] = None
    raw("20261215T010000Z", "NVDA", [a])
    assert outcomes(raw.dir)[0][1] == "noid:20261215T010000Z_NVDA.json:0"


def test_tie_on_fetched_at_uses_file_name(raw):
    same = "2026-12-15T01:00:00+00:00"
    raw("20261215T010000Z", "NVDA", [art("a1", "One")], fetched_at=same, suffix="_B")
    raw("20261215T010000Z", "NVDA", [art("a1", "One")], fetched_at=same, suffix="_A")
    got = outcomes(raw.dir)
    assert got[0][0].endswith("_A.json") and got[0][2] == "kept"


def test_deterministic(raw):
    raw("20261215T010000Z", "NVDA", [art("a1", "One"), art("a2", "Two")])
    raw("20261215T020000Z", "NVDA", [art("a2", "Two"), art("a3", "One - X")])
    assert outcomes(raw.dir) == outcomes(raw.dir)


def test_adding_later_calls_keeps_earlier_outcomes(raw):
    raw("20261215T010000Z", "NVDA", [art("a1", "One")])
    raw("20261215T020000Z", "NVDA", [art("a1", "One"), art("a2", "Two")])
    raw("20261215T030000Z", "NVDA", [art("a3", "Two")])
    before = outcomes(raw.dir)
    raw("20261215T040000Z", "NVDA", [art("a1", "One"), art("a4", "Four")])
    assert outcomes(raw.dir)[:len(before)] == before


def test_failed_call_with_results_list_has_no_articles(raw):
    path = raw("20261215T010000Z", "NVDA", [art("a1", "One")])
    import json
    rec = json.loads(path.read_text())
    rec["response"]["status"] = "error"
    path.write_text(json.dumps(rec))
    assert collection.load_records(raw.dir)[0]["articles"] == []
