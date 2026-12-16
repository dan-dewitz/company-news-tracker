import pandas as pd
import pytest

from tracker import prices
from tracker.prices import get_prices, window_stats, yahoo_symbol


@pytest.fixture(autouse=True)
def empty_cache():
    prices._CACHE.clear()


def series(n, start=100.0, end=200.0):
    idx = pd.date_range(end="2026-12-15", periods=n, freq="D")
    step = (end - start) / (n - 1)
    return pd.Series([start + step * i for i in range(n)], index=idx)


def test_yahoo_symbol():
    assert yahoo_symbol("BRK.B") == "BRK-B" and yahoo_symbol("GOOGL") == "GOOGL"


def test_window_stats_values():
    s = window_stats(series(5 * 365 + 1))
    assert s["current"] == 200.0 and s["as_of"] == "2026-12-15"
    assert s["windows"]["5y"]["start"] == 100.0 and s["windows"]["5y"]["change_pct"] == 100.0
    assert s["windows"]["3m"]["high"] == 200.0 and not s["windows"]["1y"]["partial"]
    assert s["windows"]["1y"]["low"] == pytest.approx(s["windows"]["1y"]["start"])


def test_short_history_marks_partial():
    s = window_stats(series(400))
    assert s["windows"]["5y"]["partial"] and not s["windows"]["1y"]["partial"]
    assert s["windows"]["5y"]["start"] == 100.0


def test_get_prices_uses_cache():
    calls = []

    def fetch(sym):
        calls.append(sym)
        return series(500)
    assert get_prices("BRK.B", fetch=fetch, now=1000.0)["current"] == 200.0
    get_prices("BRK.B", fetch=fetch, now=1200.0)
    assert calls == ["BRK-B"]
    get_prices("BRK.B", fetch=fetch, now=1400.0)  # past 300 s
    assert len(calls) == 2


def test_fetch_failure_returns_none_and_is_not_cached():
    calls = []

    def fetch(sym):
        calls.append(sym)
        raise RuntimeError("rate limited")
    assert get_prices("AMZN", fetch=fetch, now=1.0) is None
    assert get_prices("AMZN", fetch=fetch, now=2.0) is None
    assert len(calls) == 2


def test_empty_history_returns_none():
    assert get_prices("AMZN", fetch=lambda s: pd.Series(dtype=float), now=1.0) is None
