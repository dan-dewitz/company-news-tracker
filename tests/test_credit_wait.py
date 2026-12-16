"""Offline checks for the credit-limit wait shown on the monitor. Run with pytest or plain python."""

import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import collection  # noqa: E402
import fetch  # noqa: E402

NOW = datetime(2026, 12, 16, 0, 30, tzinfo=timezone.utc)


def _full_window(first=NOW - timedelta(hours=23, minutes=58)):
    """DAILY_CREDIT_BUDGET calls, 30 seconds apart, all inside the window."""
    return [first + timedelta(seconds=30 * i) for i in range(fetch.DAILY_CREDIT_BUDGET)]


def test_room_now_returns_now():
    stamps = _full_window()[:-2]
    assert fetch.credits_free_at(1, NOW, stamps) == NOW
    assert fetch.credits_free_at(2, NOW, stamps) == NOW


def test_full_window_waits_for_oldest_calls_to_age_out():
    stamps = _full_window()
    assert fetch.credits_free_at(1, NOW, stamps) == stamps[0] + timedelta(hours=24)
    assert fetch.credits_free_at(2, NOW, stamps) == stamps[1] + timedelta(hours=24)


def test_one_spare_credit():
    stamps = _full_window()[:-1]
    assert fetch.credits_free_at(1, NOW, stamps) == NOW
    assert fetch.credits_free_at(2, NOW, stamps) == stamps[0] + timedelta(hours=24)


def test_last_tick_from_log(tmp_path):
    log = tmp_path / "fetch.log"
    log.write_text("2026-12-15T23:51:06+00:00 credits used in last 24h: 192/192\n"
                   "  daily budget reached, skipping\n"
                   "2026-12-16T00:06:07+00:00 credits used in last 24h: 192/192\n"
                   "  daily budget reached, skipping\n")
    assert collection.last_tick_at(log) == datetime(2026, 12, 16, 0, 6, 7, tzinfo=timezone.utc)
    assert collection.last_tick_at(tmp_path / "missing.log") is None


if __name__ == "__main__":
    import tempfile
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn(Path(tempfile.mkdtemp())) if name == "test_last_tick_from_log" else fn()
    print("ok")
