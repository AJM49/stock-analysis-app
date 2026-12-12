"""Describe a daily close without confusing it with a real-time quote."""
from datetime import UTC, date, datetime
from math import isfinite

import pandas as pd

MAX_RECENT_AGE_DAYS = 5


def latest_dated_close(
    history: pd.DataFrame, *, today: date | None = None
) -> tuple[float | None, date | None, str]:
    """Return price, trading date, and a conservative recency label."""
    if history is None or not {"Date", "Close"}.issubset(history.columns):
        return None, None, "Unavailable"
    today = today or datetime.now(UTC).date()
    dates = pd.to_datetime(history["Date"], errors="coerce", utc=True)
    closes = pd.to_numeric(history["Close"], errors="coerce").astype(float)
    valid = dates.notna() & closes.map(isfinite) & closes.gt(0)
    if not valid.any():
        return None, None, "Unavailable"
    prices = pd.DataFrame({"date": dates[valid], "close": closes[valid]})
    row = prices.sort_values("date", kind="stable").iloc[-1]
    trading_date = row["date"].date()
    return describe_daily_close(float(row["close"]), trading_date, today=today)


def describe_daily_close(
    price: float, trading_date: date, *, today: date
) -> tuple[float | None, date | None, str]:
    age = (today - trading_date).days
    if age < 0 or not isfinite(price) or price <= 0:
        return None, None, "Unavailable"
    status = "Recent daily close" if age <= MAX_RECENT_AGE_DAYS else "Historical close"
    return price, trading_date, status
