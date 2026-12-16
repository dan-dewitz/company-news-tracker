"""Stock prices from Yahoo (yfinance) at question time, boiled down to a few numbers for the Keynes reading.

One 5-year daily download per ticker gives the current price and, for 3 months, 1 year and 5 years, the start
price, % change, high and low. Successes are cached in memory for 5 minutes; failures return None.
"""

import time
from datetime import timedelta

CACHE_SECONDS = 300
WINDOWS = {"3m": 91, "1y": 365, "5y": None}  # None: the whole download
_CACHE = {}  # ticker -> (fetched at, stats)


def yahoo_symbol(ticker):
    return ticker.replace(".", "-")


def _default_fetch(symbol):
    import yfinance  # imported here so tests never need it

    return yfinance.Ticker(symbol).history(period="5y", interval="1d")["Close"]


def window_stats(closes):
    """closes: daily closes indexed by date, oldest first."""
    closes = closes.dropna()
    last_date = closes.index[-1]
    windows = {}
    for name, days in WINDOWS.items():
        if days is None:
            part = closes
            partial = (last_date - closes.index[0]) < timedelta(days=5 * 365 - 7)
        else:
            cutoff = last_date - timedelta(days=days)
            part = closes[closes.index >= cutoff]
            partial = closes.index[0] > cutoff
        start = float(part.iloc[0])
        windows[name] = {
            "start": round(start, 2),
            "change_pct": round((float(closes.iloc[-1]) / start - 1) * 100, 1),
            "high": round(float(part.max()), 2),
            "low": round(float(part.min()), 2),
            "partial": bool(partial),
        }
    return {"current": round(float(closes.iloc[-1]), 2), "as_of": last_date.strftime("%Y-%m-%d"), "windows": windows}


def get_prices(ticker, fetch=None, now=None):
    now = time.time() if now is None else now
    hit = _CACHE.get(ticker)
    if hit and now - hit[0] < CACHE_SECONDS:
        return hit[1]
    try:
        closes = (fetch or _default_fetch)(yahoo_symbol(ticker))
        if closes is None or len(closes.dropna()) == 0:
            return None
        stats = window_stats(closes)
    except Exception:
        return None
    _CACHE[ticker] = (now, stats)
    return stats
