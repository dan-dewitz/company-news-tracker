"""Deterministic per-company dedup of the articles in the raw calls.

Each article in each call gets exactly one outcome, checked in this order:
  duplicate_flag  NewsData marked it duplicate: true
  repeat_id       this company already kept an article with the same id
  repeat_title    this company already kept an article with the same normalized title
  kept            first seen for this company, in this call

Calls must come in (fetched_at, file name) order, as collection.load_records() returns them.
Outcomes for a call depend only on earlier calls, so adding newer raw files never changes them.
"""

import re

_SUFFIX_RE = re.compile(r"\s+[-|]\s+[^-|]{1,40}$")  # " - Investor's Business Daily", " | Reuters"
_NON_ALNUM_RE = re.compile(r"[^a-z0-9 ]+")


def normalize_title(title):
    if not isinstance(title, str):
        return ""
    t = _SUFFIX_RE.sub("", title.strip()).lower()
    t = _NON_ALNUM_RE.sub(" ", t)
    return " ".join(t.split())


def article_id(article, call_file, position):
    return article.get("id") or article.get("article_id") or f"noid:{call_file}:{position}"


def dedupe(records):
    """Return one row per article per call, in input order."""
    kept_ids = {}     # slot -> set of ids
    kept_titles = {}  # slot -> {normalized title: id that kept it}
    rows = []
    for rec in records:
        slot, call_file = rec["slot"], rec["call_file"]
        ids = kept_ids.setdefault(slot, set())
        titles = kept_titles.setdefault(slot, {})
        for position, article in enumerate(rec["articles"]):
            aid = article_id(article, call_file, position)
            norm = normalize_title(article.get("title"))
            matched = None
            if article.get("duplicate"):
                outcome = "duplicate_flag"
            elif aid in ids:
                outcome = "repeat_id"
            elif norm and norm in titles:
                outcome, matched = "repeat_title", titles[norm]
            else:
                outcome = "kept"
                ids.add(aid)
                if norm:
                    titles[norm] = aid
            rows.append({"call_file": call_file, "slot": slot, "position": position,
                         "article_id": aid, "normalized_title": norm, "outcome": outcome,
                         "matched_article_id": matched, "article": article})
    return rows
