"""Intraday quote plane: current prices for display only.

Two data planes, kept apart on purpose:
- Bars plane (market_data_gateway): completed daily bars in Neon; feeds
  backtests and paper fills.
- Quote plane (this module): intraday quotes with a short TTL; feeds
  display and provisional overlays only.

Quotes are NEVER written to the market-data cache — a partial intraday
price persisted as a daily bar would corrupt backtest/fill honesty.

Fallback chain: Finnhub (primary) -> yfinance fast_info -> None.
Callers render None as "last close (date)" from the bars plane.
This module never raises.
"""
from __future__ import annotations

import os
import threading
import time as time_module
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any, Callable

import requests

from core.app_logging import log_warning
from core.market_clock import market_state
from core.ticker import clean_ticker_symbol, is_valid_ticker_format

FINNHUB_QUOTE_URL = "https://finnhub.io/api/v1/quote"
QUOTE_TTL_SECONDS = 30
HTTP_TIMEOUT_SECONDS = 5
# Finnhub free tier: 60 calls/min. Stay under it with headroom; requests
# beyond the cap in a rolling minute are served stale-from-cache or None
# rather than burning quota.
MAX_PROVIDER_CALLS_PER_MINUTE = 50

# Finnhub US quotes may be delayed on the free tier; label honestly.
DELAY_LABEL_FINNHUB = "may be delayed"
DELAY_LABEL_YFINANCE = "may be delayed"


@dataclass(frozen=True)
class Quote:
    ticker: str
    price: float
    prev_close: float | None
    change: float | None
    change_pct: float | None  # percent, e.g. 3.24 means +3.24%
    open: float | None
    high: float | None
    low: float | None
    as_of_utc: datetime       # provider timestamp when given, else fetch time
    source: str               # "Finnhub" | "Yahoo Finance"
    delay_label: str
    market_state: str         # pre | open | after | closed, at fetch time


def get_finnhub_key() -> str | None:
    """Same pattern as the Alpha Vantage key: st.secrets, then env."""
    api_key = None
    try:
        import streamlit as st

        api_key = st.secrets.get("FINNHUB_API_KEY")
    except Exception:
        api_key = None
    if not api_key:
        api_key = os.getenv("FINNHUB_API_KEY")
    if not api_key:
        return None
    return str(api_key).strip() or None


def finnhub_configured() -> bool:
    return get_finnhub_key() is not None


class QuoteService:
    """TTL-cached, rate-capped quote fetcher. Never raises, never persists."""

    def __init__(
        self,
        *,
        finnhub_fetcher: Callable[[str], Quote | None] | None = None,
        yfinance_fetcher: Callable[[str], Quote | None] | None = None,
        ttl_seconds: float = QUOTE_TTL_SECONDS,
        max_calls_per_minute: int = MAX_PROVIDER_CALLS_PER_MINUTE,
        clock: Callable[[], float] | None = None,
    ):
        self._finnhub = finnhub_fetcher or _fetch_finnhub_quote
        self._yfinance = yfinance_fetcher or _fetch_yfinance_quote
        self._ttl = ttl_seconds
        self._max_calls = max_calls_per_minute
        self._clock = clock or time_module.monotonic
        self._cache: dict[str, tuple[float, Quote]] = {}
        self._call_times: list[float] = []
        self._lock = threading.Lock()

    # -- public ---------------------------------------------------------

    def get_quote(self, ticker: str) -> Quote | None:
        quotes = self.get_quotes([ticker])
        clean = clean_ticker_symbol(ticker)
        return quotes.get(clean)

    def get_quotes(self, tickers: list[str]) -> dict[str, Quote]:
        """Batch fetch with dedupe/coalescing. Missing tickers are absent."""
        wanted: list[str] = []
        for raw in tickers or []:
            clean = clean_ticker_symbol(raw)
            valid, _ = is_valid_ticker_format(clean)
            if clean and valid and clean not in wanted:
                wanted.append(clean)

        result: dict[str, Quote] = {}
        to_fetch: list[str] = []
        now = self._clock()
        with self._lock:
            for clean in wanted:
                hit = self._cache.get(clean)
                if hit and now - hit[0] < self._ttl:
                    result[clean] = hit[1]
                else:
                    to_fetch.append(clean)

        for clean in to_fetch:
            quote = self._fetch_one(clean)
            if quote is not None:
                result[clean] = quote
                with self._lock:
                    self._cache[clean] = (self._clock(), quote)
            else:
                # Serve stale cache over nothing when providers fail or
                # the rate cap blocks a refresh; the as_of timestamp and
                # delay label keep it honest.
                with self._lock:
                    hit = self._cache.get(clean)
                if hit:
                    result[clean] = hit[1]
        return result

    def clear_cache(self) -> None:
        with self._lock:
            self._cache.clear()
            self._call_times.clear()

    # -- internals ------------------------------------------------------

    def _rate_cap_allows(self) -> bool:
        now = self._clock()
        with self._lock:
            self._call_times = [t for t in self._call_times if now - t < 60]
            if len(self._call_times) >= self._max_calls:
                return False
            self._call_times.append(now)
            return True

    def _fetch_one(self, clean: str) -> Quote | None:
        if not self._rate_cap_allows():
            log_warning(f"Quote rate cap reached; skipping provider call for {clean}")
            return None
        for fetcher in (self._finnhub, self._yfinance):
            try:
                quote = fetcher(clean)
            except Exception:
                quote = None
            if quote is not None and quote.price and quote.price > 0:
                return quote
        return None


def _make_quote(
    ticker: str,
    price: Any,
    prev_close: Any,
    open_: Any = None,
    high: Any = None,
    low: Any = None,
    as_of_utc: datetime | None = None,
    source: str = "",
    delay_label: str = "",
) -> Quote | None:
    try:
        price_f = float(price)
    except (TypeError, ValueError):
        return None
    if price_f <= 0:
        return None

    def _opt(value: Any) -> float | None:
        try:
            number = float(value)
        except (TypeError, ValueError):
            return None
        return number if number > 0 else None

    prev = _opt(prev_close)
    change = price_f - prev if prev else None
    change_pct = (change / prev * 100) if prev and change is not None else None
    return Quote(
        ticker=ticker,
        price=price_f,
        prev_close=prev,
        change=change,
        change_pct=change_pct,
        open=_opt(open_),
        high=_opt(high),
        low=_opt(low),
        as_of_utc=as_of_utc or datetime.now(timezone.utc),
        source=source,
        delay_label=delay_label,
        market_state=market_state(),
    )


def _fetch_finnhub_quote(ticker: str) -> Quote | None:
    api_key = get_finnhub_key()
    if not api_key:
        return None
    try:
        response = requests.get(
            FINNHUB_QUOTE_URL,
            params={"symbol": ticker, "token": api_key},
            timeout=HTTP_TIMEOUT_SECONDS,
        )
        if response.status_code != 200:
            log_warning(f"Finnhub quote HTTP {response.status_code} for {ticker}")
            return None
        payload = response.json()
    except Exception:
        log_warning(f"Finnhub quote request failed for {ticker}")
        return None
    if not isinstance(payload, dict):
        return None
    # Finnhub fields: c=current, pc=prev close, o/h/l, t=unix timestamp.
    # Unknown symbol returns zeros — _make_quote rejects price <= 0.
    as_of = None
    timestamp = payload.get("t")
    if timestamp:
        try:
            as_of = datetime.fromtimestamp(float(timestamp), tz=timezone.utc)
        except (TypeError, ValueError, OverflowError, OSError):
            as_of = None
    return _make_quote(
        ticker,
        payload.get("c"),
        payload.get("pc"),
        open_=payload.get("o"),
        high=payload.get("h"),
        low=payload.get("l"),
        as_of_utc=as_of,
        source="Finnhub",
        delay_label=DELAY_LABEL_FINNHUB,
    )


def _fetch_yfinance_quote(ticker: str) -> Quote | None:
    try:
        import yfinance as yf

        fast = yf.Ticker(ticker).fast_info
        price = fast.get("lastPrice") if hasattr(fast, "get") else None
        if price is None:
            price = getattr(fast, "last_price", None)
        prev = fast.get("previousClose") if hasattr(fast, "get") else None
        if prev is None:
            prev = getattr(fast, "previous_close", None)
        open_ = fast.get("open") if hasattr(fast, "get") else None
        high = fast.get("dayHigh") if hasattr(fast, "get") else None
        low = fast.get("dayLow") if hasattr(fast, "get") else None
    except Exception:
        log_warning(f"yfinance quote failed for {ticker}")
        return None
    return _make_quote(
        ticker,
        price,
        prev,
        open_=open_,
        high=high,
        low=low,
        source="Yahoo Finance",
        delay_label=DELAY_LABEL_YFINANCE,
    )


_default_service = QuoteService()


def get_quote(ticker: str) -> Quote | None:
    return _default_service.get_quote(ticker)


def get_quotes(tickers: list[str]) -> dict[str, Quote]:
    return _default_service.get_quotes(tickers)


def clear_quote_cache() -> None:
    _default_service.clear_cache()
