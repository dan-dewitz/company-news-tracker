"""Shared test helpers: write fake raw files shaped like fetch.py's output into a temp folder."""

import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))


@pytest.fixture(autouse=True)
def _pipeline_log_in_tmp(tmp_path, monkeypatch):
    """Keep tests out of the real logs/pipeline.log: log to a temp file, drop the handler afterwards."""
    from tracker import call_summaries

    monkeypatch.setattr(call_summaries, "LOG_PATH", tmp_path / "pipeline.log")
    yield
    for handler in list(call_summaries.log.handlers):
        call_summaries.log.removeHandler(handler)
        handler.close()


def art(id, title="", duplicate=False, published="2026-12-15T10:00:00Z", source="Example", desc="d"):
    return {"id": id, "title": title, "meta_description": desc, "url": f"https://x/{id}",
            "published_at": published, "duplicate": duplicate, "language": "en",
            "source": {"name": source, "priority": 100},
            "ai": {"sentiment": {"label": "neutral"}}}


@pytest.fixture
def raw(tmp_path):
    """raw(name_stamp, slot, articles, fetched_at=None, http_status=200) -> Path of the written file.

    name_stamp like "20261215T010000Z"; the file is named f"{name_stamp}_{slot}.json".
    """
    folder = tmp_path / "raw" / "2026-12-15"
    folder.mkdir(parents=True, exist_ok=True)

    def write(stamp, slot, articles, fetched_at=None, http_status=200, suffix=""):
        if fetched_at is None:
            s = stamp
            fetched_at = f"{s[:4]}-{s[4:6]}-{s[6:8]}T{s[9:11]}:{s[11:13]}:{s[13:15]}+00:00"
        response = ({"status": "success", "results": articles} if http_status == 200
                    else {"status": "error", "results": {"code": "RateLimitExceeded", "message": "too many"}})
        record = {"tick_id": stamp, "tick_call": 1, "fetched_at": fetched_at, "slot": slot,
                  "tickers": [slot], "params": {"q_in_title": slot}, "shared_filters": {},
                  "endpoint": "https://newsdata.io/api/2/news", "http_status": http_status,
                  "response": response}
        path = folder / f"{stamp}_{slot}{suffix}.json"
        path.write_text(json.dumps(record))
        return path

    write.dir = tmp_path / "raw"
    return write
