"""Live-quote display helpers (Phase 1 Sprint 2 UI overlay).

Quote plane is display-only: nothing here writes the market-data cache,
feeds backtests, or changes valuation/fill math. Positions keep their
bars-plane "Current Price"; live columns sit beside it, labeled.

Access policy: quotes are strictly owner-only. Demo visitors and
unconfigured runs get labeled last closes and zero provider calls.
This is deliberately stricter than can_trigger_provider_refresh()
(which allows unconfigured local dev): refreshes there are explicit
button clicks, while quote fetches happen automatically on page load,
so auto-spending quota requires a verified owner session.
"""
from __future__ import annotations

from datetime import date, datetime, timezone
from math import isfinite
from typing import Any, Callable

import pandas as pd

from core.market_clock import ET, et_today
from core.price_freshness import describe_price_source

PROVISIONAL_LABEL = "today (in progress)"
# Provisional overlay only while today's session is live or just ended;
# pre-market/closed quotes are yesterday's story, not a today bar.
PROVISIONAL_STATES = ("open", "after")


def quotes_allowed(mode: str | None = None) -> bool:
    """Only a verified owner session may spend quote quota."""
    if mode is None:
        from ui.owner_access import access_mode

        mode = access_mode()
    return mode == "owner"


def fetch_quotes(
    tickers: list[str],
    *,
    mode: str | None = None,
    fetcher: Callable[[list[str]], dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """One batched quote lookup for all tickers. Never raises.

    Demo mode returns {} without touching the provider. The quote
    service's 30s TTL cache + rate cap apply inside the fetcher.
    """
    unique = list(dict.fromkeys(
        str(t).strip().upper() for t in tickers or [] if str(t).strip()
    ))
    if not unique or not quotes_allowed(mode):
        return {}
    if fetcher is None:
        from services.quote_service import get_quotes

        fetcher = get_quotes
    try:
        return dict(fetcher(unique) or {})
    except Exception:
        return {}


def _quote_et_date(quote: Any) -> date | None:
    as_of = getattr(quote, "as_of_utc", None)
    if as_of is None:
        return None
    if as_of.tzinfo is None:
        as_of = as_of.replace(tzinfo=timezone.utc)
    return as_of.astimezone(ET).date()


def _newest_bar_date(history: pd.DataFrame | None) -> date | None:
    if history is None or history.empty or "Date" not in history.columns:
        return None
    dates = pd.to_datetime(history["Date"], errors="coerce").dropna()
    return dates.max().date() if not dates.empty else None


def provisional_bar(
    quote: Any,
    history: pd.DataFrame | None,
    *,
    today: date | None = None,
) -> dict[str, Any] | None:
    """Today's in-progress bar from a quote, or None when not honest.

    Requires: quote exists, market open/after, quote timestamp is
    today (ET), and the bars cache does not already hold a final bar
    for today. Display-only; callers must never persist this.
    """
    if quote is None:
        return None
    price = getattr(quote, "price", None)
    if price is None or not isfinite(float(price)) or float(price) <= 0:
        return None
    if getattr(quote, "market_state", "closed") not in PROVISIONAL_STATES:
        return None
    today = today or et_today()
    if _quote_et_date(quote) != today:
        return None
    newest = _newest_bar_date(history)
    if newest is not None and newest >= today:
        return None  # final bar already cached; no provisional needed

    def _level(value: Any) -> float:
        try:
            level = float(value)
        except (TypeError, ValueError):
            return float(price)
        return level if isfinite(level) and level > 0 else float(price)

    open_ = _level(getattr(quote, "open", None))
    high = max(_level(getattr(quote, "high", None)), open_, float(price))
    low = min(_level(getattr(quote, "low", None)), open_, float(price))
    return {
        "Date": pd.Timestamp(today),
        "Open": open_,
        "High": high,
        "Low": low,
        "Close": float(price),
    }


def chart_frame(
    history: pd.DataFrame,
    quote: Any = None,
    *,
    today: date | None = None,
) -> tuple[pd.DataFrame, dict[str, Any] | None]:
    """Close series for the price chart + optional provisional overlay.

    Returns (frame indexed by Date, provisional bar or None). When a
    provisional bar applies the frame gains a "today (in progress)"
    column holding only the last final close and today's quote price,
    so the chart draws a distinct segment into today. The input
    history is never mutated and nothing is persisted.
    """
    chart_data = history[["Date", "Close"]].copy()
    chart_data["Date"] = pd.to_datetime(chart_data["Date"], errors="coerce")
    chart_data["Close"] = pd.to_numeric(chart_data["Close"], errors="coerce")
    chart_data = chart_data.dropna(subset=["Date", "Close"]).sort_values("Date")
    bar = provisional_bar(quote, chart_data, today=today)
    if bar is None or chart_data.empty:
        return chart_data.set_index("Date"), None
    last = chart_data.iloc[-1]
    overlay = pd.DataFrame(
        [
            {"Date": last["Date"], "Close": float("nan"),
             PROVISIONAL_LABEL: float(last["Close"])},
            {"Date": bar["Date"], "Close": float("nan"),
             PROVISIONAL_LABEL: bar["Close"]},
        ]
    )
    frame = pd.concat([chart_data, overlay], ignore_index=True)
    frame = frame.sort_values("Date").set_index("Date")
    return frame, bar


def quote_display(
    quote: Any,
    last_close_date: date | None,
    *,
    now_utc: datetime | None = None,
) -> tuple[str, str | None, str]:
    """(price text, day-change text or None, freshness label).

    Quote present: live/delayed price + signed day change. Quote
    absent: caller shows its last close; label says so honestly.
    """
    label = describe_price_source(quote, last_close_date, now_utc=now_utc)
    if quote is None or label == "Unavailable" or label.startswith("Last close"):
        return "N/A", None, label
    change_pct = getattr(quote, "change_pct", None)
    delta = (
        f"{float(change_pct):+.2f}% today"
        if change_pct is not None and isfinite(float(change_pct))
        else None
    )
    return f"${float(quote.price):,.2f}", delta, label


def _parse_date(value: Any) -> date | None:
    if value is None:
        return None
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    try:
        parsed = pd.to_datetime(value, errors="coerce")
    except Exception:
        return None
    return None if pd.isna(parsed) else parsed.date()


def add_live_quote_columns(
    dataframe: pd.DataFrame,
    *,
    mode: str | None = None,
    fetcher: Callable[[list[str]], dict[str, Any]] | None = None,
    date_column: str | None = "Price Date",
    now_utc: datetime | None = None,
) -> pd.DataFrame:
    """Copy of a positions frame with Live Price / Day Change % / Quote.

    One batched fetch for every ticker in the frame (no per-row
    provider calls). Demo mode: no fetch, Live Price empty, Quote
    column labels the last close. Existing columns/math untouched.
    """
    if dataframe is None or dataframe.empty or "Ticker" not in dataframe.columns:
        return dataframe
    result = dataframe.copy()
    tickers = [str(t).strip().upper() for t in result["Ticker"]]
    quotes = fetch_quotes(tickers, mode=mode, fetcher=fetcher)
    live_prices, day_changes, labels = [], [], []
    for position, ticker in enumerate(tickers):
        quote = quotes.get(ticker)
        last_close = (
            _parse_date(result[date_column].iloc[position])
            if date_column and date_column in result.columns
            else None
        )
        if quote is not None:
            live_prices.append(float(quote.price))
            change_pct = getattr(quote, "change_pct", None)
            day_changes.append(
                float(change_pct)
                if change_pct is not None and isfinite(float(change_pct))
                else float("nan")
            )
        else:
            live_prices.append(float("nan"))
            day_changes.append(float("nan"))
        labels.append(describe_price_source(quote, last_close, now_utc=now_utc))
    result["Live Price"] = live_prices
    result["Day Change %"] = day_changes
    result["Quote"] = labels
    return result
