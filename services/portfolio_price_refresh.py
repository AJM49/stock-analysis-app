"""Bounded, explicit refreshes for owner-only Portfolio price gaps."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from math import isfinite
import re

import pandas as pd
from sqlalchemy import text

from core.market_clock import et_today
from core.price_freshness import latest_dated_close
from core.provider_errors import is_provider_quota_error
from core.ticker import is_valid_ticker_format
from database import MarketDataCache, get_database_session, utc_now
from market_data import set_market_data_quota_limited
from services.market_data_service import (
    PERIOD_LIMITS,
    fetch_alpha_vantage_daily_data,
    get_current_price,
    get_stock_data,
)
from portfolio import missing_portfolio_prices

MAX_REFRESH_TICKERS = 5


@dataclass(frozen=True)
class PriceRefresh:
    status: str
    detail: str


def _provider_failure(error: str) -> PriceRefresh:
    lowered = str(error).lower()
    if is_provider_quota_error(error) or re.search(r"\b429\b", lowered):
        return PriceRefresh("Provider limit", "Stopped this batch to preserve quota.")
    if "missing alpha vantage api key" in lowered:
        return PriceRefresh("Provider not configured", "Check the app's market-data configuration.")
    if any(word in lowered for word in ("symbol not found", "invalid symbol", "unknown symbol")):
        return PriceRefresh("Ticker not found by provider", "Check the saved symbol and exchange before retrying.")
    if "no market data found" in lowered:
        return PriceRefresh("No quote returned", "Check the ticker and exchange; this is not proof the ticker is invalid.")
    if "timed out" in lowered:
        return PriceRefresh("Timed out", "The provider did not respond in time.")
    return PriceRefresh("Refresh failed", "The provider did not return a usable response.")


def _valid_history_rows(history: pd.DataFrame, today: date) -> dict:
    clock = pd.to_datetime(history["Date"], errors="coerce", utc=True).dt.date
    closes = pd.to_numeric(history["Close"], errors="coerce").astype(float)
    valid = clock.notna() & clock.le(today) & closes.gt(0) & closes.map(isfinite)
    rows = {}
    for day, (_, row) in zip(clock[valid], history.loc[valid].iterrows()):
        if day in rows and float(row["Close"]) != float(rows[day]["Close"]):
            raise ValueError("Conflicting closes for the same trading day")
        rows[day] = row
    return rows


def _optional_number(value):
    try:
        value = float(value)
        return value if isfinite(value) else None
    except (ValueError, TypeError, OverflowError):
        return None


def append_portfolio_prices(ticker: str, history: pd.DataFrame, today: date) -> None:
    """Add valid new dates only; never delete or overwrite last good records."""
    rows = _valid_history_rows(history, today)
    if not rows:
        raise ValueError("No valid closes")
    with get_database_session() as session:
        dialect = session.get_bind().dialect.name
        if dialect == "postgresql":
            session.execute(text("SELECT pg_advisory_xact_lock(hashtext(:symbol))"),
                            {"symbol": "portfolio-close:" + ticker})
        elif dialect == "sqlite":
            session.execute(text("BEGIN IMMEDIATE"))
        existing = {
            day for (day,) in session.query(MarketDataCache.price_date)
            .filter(MarketDataCache.ticker == ticker, MarketDataCache.price_date.in_(list(rows)),
                    MarketDataCache.close_price > 0, MarketDataCache.close_price < float("inf")).all()
        }
        now = utc_now()
        for day, row in rows.items():
            if day in existing:
                continue
            volume = _optional_number(row.get("Volume"))
            session.add(MarketDataCache(
                ticker=ticker, price_date=day, close_price=float(row["Close"]),
                open_price=_optional_number(row.get("Open")),
                high_price=_optional_number(row.get("High")),
                low_price=_optional_number(row.get("Low")),
                volume=int(volume) if volume is not None and 0 <= volume < 2**31 else None,
                fetched_at=now,
            ))
        session.commit()


def pending_portfolio_tickers(portfolio_df, earlier: dict[str, PriceRefresh]) -> list[str]:
    if portfolio_df is None or portfolio_df.empty or "Ticker" not in portfolio_df:
        return []
    tickers = list(dict.fromkeys(portfolio_df.loc[missing_portfolio_prices(portfolio_df), "Ticker"]))
    return sorted(tickers, key=lambda ticker: ticker in earlier and earlier[ticker].status not in {
        "Provider limit", "Not attempted",
    })


def refresh_portfolio_prices(portfolio_df, *, earlier=None, today: date | None = None) -> dict[str, PriceRefresh]:
    """Try at most five affected tickers; stop on a limit or missing key."""
    # Market-date semantics: ET, not server UTC (evening ET is
    # already tomorrow in UTC).
    today = today or et_today()
    if portfolio_df is None or portfolio_df.empty or "Ticker" not in portfolio_df:
        return {}
    results = {} if earlier is None else dict(earlier)
    pending = pending_portfolio_tickers(portfolio_df, results)
    for index, ticker in enumerate(pending[:MAX_REFRESH_TICKERS]):
        valid, _ = is_valid_ticker_format(ticker)
        if not valid:
            results[ticker] = PriceRefresh("Invalid ticker format", "Check the saved symbol before retrying.")
            continue
        results.pop(ticker, None)
        try:
            history, error = fetch_alpha_vantage_daily_data(ticker)
            if error:
                outcome = _provider_failure(error)
                results[ticker] = outcome
                if outcome.status in {"Provider limit", "Provider not configured"}:
                    if outcome.status == "Provider limit":
                        set_market_data_quota_limited()
                    for remaining in pending[index + 1:]:
                        results[remaining] = PriceRefresh("Not attempted", outcome.status + " stopped the batch.")
                    break
                continue
            recent, day, status = latest_dated_close(history, today=today)
            if recent is None:
                results[ticker] = PriceRefresh("No usable close", "No valid dated price was returned.")
                continue
            if status != "Recent daily close":
                results[ticker] = PriceRefresh("Stale provider quote", f"Latest returned close: {day}. Cache unchanged.")
                continue
            try:
                append_portfolio_prices(ticker, history, today)
            except ValueError:
                results[ticker] = PriceRefresh("Conflicting price data", "No prices were saved.")
                continue
            except Exception:
                results[ticker] = PriceRefresh("Cache write failed", "The provider responded, but no prices were saved.")
                continue

            results[ticker] = PriceRefresh("Updated", f"Recent close saved for {day}.")
            # Limit cache invalidation to this ticker. The Portfolio reads the database directly.
            for period in PERIOD_LIMITS:
                get_stock_data.clear(ticker, period, force_refresh=False, cache_only=True)
            get_stock_data.clear(ticker, cache_only=True)
            get_current_price.clear(ticker)
        except Exception:
            if ticker not in results or results[ticker].status != "Updated":
                results[ticker] = PriceRefresh("Refresh failed", "The ticker could not be refreshed.")
    active_tickers = set(portfolio_df["Ticker"])
    return {ticker: result for ticker, result in results.items() if ticker in active_tickers}
