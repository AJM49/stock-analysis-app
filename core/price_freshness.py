"""Describe a price without confusing a daily close with a live quote.

Label vocabulary (one honest phrase per data plane):
- "Live quote" / "Delayed quote" — intraday quote plane, with as-of time.
- "Last close (YYYY-MM-DD)" — newest completed daily bar.
- "Recent daily close" / "Historical close" — legacy bar labels, kept for
  existing surfaces.
- "Unavailable".
"""
from datetime import date, datetime, timezone
from math import isfinite
from typing import Any

import pandas as pd

from core.market_clock import ET, et_today

MAX_RECENT_AGE_DAYS = 5
# A quote older than this during a session is labeled delayed, not live.
LIVE_QUOTE_MAX_AGE_SECONDS = 120


def latest_dated_close(
    history: pd.DataFrame, *, today: date | None = None
) -> tuple[float | None, date | None, str]:
    """Return price, trading date, and a conservative recency label."""
    if history is None or not {"Date", "Close"}.issubset(history.columns):
        return None, None, "Unavailable"
    today = today or et_today()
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


def describe_quote(quote: Any, *, now_utc: datetime | None = None) -> str:
    """Label an intraday quote: live vs delayed, with ET as-of time.

    Accepts the quote_service.Quote dataclass (duck-typed to avoid a
    core -> services import). Returns "Unavailable" for None/bad input.
    """
    if quote is None:
        return "Unavailable"
    as_of = getattr(quote, "as_of_utc", None)
    price = getattr(quote, "price", None)
    if as_of is None or price is None or not isfinite(float(price)) or float(price) <= 0:
        return "Unavailable"
    if as_of.tzinfo is None:
        as_of = as_of.replace(tzinfo=timezone.utc)
    now = now_utc or datetime.now(timezone.utc)
    if now.tzinfo is None:
        now = now.replace(tzinfo=timezone.utc)
    age_seconds = (now - as_of).total_seconds()
    state = getattr(quote, "market_state", "closed")
    source = getattr(quote, "source", "") or "quote"
    as_of_et = as_of.astimezone(ET).strftime("%I:%M %p ET").lstrip("0")
    if state == "open" and 0 <= age_seconds <= LIVE_QUOTE_MAX_AGE_SECONDS:
        return f"Live quote · as of {as_of_et} · {source}"
    return f"Delayed quote · as of {as_of_et} · {source}"


def describe_last_close(trading_date: date | None) -> str:
    """Label the bars-plane fallback: 'Last close (2026-12-16)'."""
    if trading_date is None:
        return "Unavailable"
    return f"Last close ({trading_date.isoformat()})"


def describe_price_source(
    quote: Any | None,
    trading_date: date | None,
    *,
    now_utc: datetime | None = None,
) -> str:
    """Prefer a quote label; fall back to last-close; else Unavailable."""
    label = describe_quote(quote, now_utc=now_utc)
    if label != "Unavailable":
        return label
    return describe_last_close(trading_date)
