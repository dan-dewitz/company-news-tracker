"""Offline checks for the collector's title searches. Run with pytest or plain python."""

import sys
import urllib.parse
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import fetch  # noqa: E402

# docs/superpowers/specs/2026-12-17-search-phrasings-design.md
EXPECTED = {
    "GE": '"GE Aerospace" OR "CFM International" OR "CFM LEAP" OR GE9X OR GEnx',
    "XOM": 'ExxonMobil OR Exxon OR "Darren Woods" OR Stabroek',
    "LLY": '"Eli Lilly" OR Zepbound OR Mounjaro OR orforglipron',
    "BRK.B": "Berkshire",
    "NEE": 'NextEra OR "Florida Power & Light"',
    "NVDA": "Nvidia",
    "GOOGL": "Alphabet OR Google",
    "AMZN": "Amazon OR AWS",
    "WMT": "Walmart",
    "LIN": "Linde",
    "WELL": "Welltower",
}


def test_searches_match_spec():
    assert {c["slot"]: c["params"]["q_in_title"] for c in fetch.COMPANIES} == EXPECTED


def test_or_searches_quote_multiword_names():
    # Unquoted, NewsData splits a name inside an OR search: `Darren Woods` matched any "Darren".
    for c in fetch.COMPANIES:
        q = c["params"]["q_in_title"]
        if " OR " in q:
            for term in q.split(" OR "):
                assert " " not in term or (term.startswith('"') and term.endswith('"')), (c["slot"], term)


def test_ampersand_is_url_encoded():
    nee = next(c for c in fetch.COMPANIES if c["slot"] == "NEE")
    assert "Power+%26+Light" in urllib.parse.urlencode(nee["params"])


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
    print("ok")
