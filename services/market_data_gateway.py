"""MarketDataGateway: one cache-first door for price history.

Pages ask the gateway; the gateway owns cache reads, live fallback,
write-through, staleness, and provenance. It never raises for data
problems: worst case it returns an empty PriceHistory with
source="none" and the caller renders its existing empty state.

Rules (explicit, tested):
- Stale: newest bar older than STALE_AFTER_DAYS (3) calendar days
  versus ``today`` (injectable for tests). 3 days covers a normal
  weekend; a Monday run sees Friday's close as fresh.
- Coverage: cached data must reach back to within
  COVERAGE_GRACE_DAYS (10) of the requested window start
  (today - period_days), unless the ticker simply has less history
  than the window (e.g. recent IPO) — that case is detected by the
  live fetch returning no earlier bars, so a coverage gap triggers
  one live fetch and then live data is authoritative.
- Write-through merges cached + live bars (live wins per date)
  before saving, because save_market_data_cache replaces ALL rows
  for a ticker; writing only the requested period would truncate
  longer cached history.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from typing import Any, Callable

import pandas as pd

from core.market_clock import et_today

STANDARD_COLUMNS = ["Date", "Open", "High", "Low", "Close", "Volume"]

PERIOD_DAYS = {"6mo": 183, "1y": 366, "2y": 731, "5y": 1827}

STALE_AFTER_DAYS = 3
COVERAGE_GRACE_DAYS = 10


@dataclass
class PriceHistory:
    ticker: str
    data: pd.DataFrame
    source: str  # "cache" | "live" | "live:<provider>" | "none"
    as_of: date | None
    fetched_at: datetime
    stale: bool
    rows: int


def normalize_yfinance_history(history: pd.DataFrame) -> pd.DataFrame:
    """Normalize yfinance history into the standard schema.

    Moved here from pages/2_Backtesting.py so the gateway and any
    page share one normalization. Raises ValueError on missing
    columns; the gateway catches it as a live-fetch failure.
    """
    if history is None or history.empty:
        return pd.DataFrame(columns=STANDARD_COLUMNS)

    normalized = history.reset_index()

    if "Date" not in normalized.columns and "Datetime" in normalized.columns:
        normalized = normalized.rename(columns={"Datetime": "Date"})

    missing = [c for c in STANDARD_COLUMNS if c not in normalized.columns]
    if missing:
        raise ValueError(f"Missing required market data columns: {missing}")

    normalized = normalized[STANDARD_COLUMNS].copy()
    normalized["Date"] = pd.to_datetime(normalized["Date"], errors="coerce")
    if getattr(normalized["Date"].dt, "tz", None) is not None:
        normalized["Date"] = normalized["Date"].dt.tz_localize(None)
    for column in ["Open", "High", "Low", "Close", "Volume"]:
        normalized[column] = pd.to_numeric(normalized[column], errors="coerce")

    normalized = normalized.dropna(subset=["Date", "Close"])
    normalized = normalized[normalized["Close"] > 0]
    return normalized.sort_values("Date").reset_index(drop=True)


def cached_rows_to_frame(rows: list[Any]) -> pd.DataFrame:
    """Convert MarketDataCache rows to the standard schema.

    Local implementation (not services.market_data_service) so the
    gateway stays importable without Streamlit/DB side effects.
    """
    if not rows:
        return pd.DataFrame(columns=STANDARD_COLUMNS)
    frame = pd.DataFrame(
        [
            {
                "Date": row.price_date,
                "Open": row.open_price,
                "High": row.high_price,
                "Low": row.low_price,
                "Close": row.close_price,
                "Volume": row.volume,
            }
            for row in rows
        ]
    )
    frame["Date"] = pd.to_datetime(frame["Date"], errors="coerce")
    for column in ["Open", "High", "Low", "Close", "Volume"]:
        frame[column] = pd.to_numeric(frame[column], errors="coerce")
    frame = frame.dropna(subset=["Date", "Close"])
    frame = frame[frame["Close"] > 0]
    return frame.sort_values("Date").reset_index(drop=True)


def _default_cache_reader(ticker: str) -> list[Any]:
    from db.queries import get_cached_market_data

    return get_cached_market_data(ticker)


def _default_cache_writer(ticker: str, frame: pd.DataFrame) -> Any:
    from db.queries import save_market_data_cache

    return save_market_data_cache(ticker, frame)


def _default_live_fetcher(ticker: str, period: str):
    """Failover chain: yfinance -> Alpha Vantage -> Stooq.

    Returns (frame, provider_label) so provenance names the actual
    provider. Lazy import: bars_providers imports this module's
    normalization helpers.
    """
    from services.bars_providers import fetch_bars_with_failover

    return fetch_bars_with_failover(ticker, period)


class MarketDataGateway:
    """Cache-first price history with provenance. Never raises."""

    def __init__(
        self,
        cache_reader: Callable[[str], list[Any]] | None = None,
        cache_writer: Callable[[str, pd.DataFrame], Any] | None = None,
        live_fetcher: Callable[[str, str], pd.DataFrame] | None = None,
        today: Callable[[], date] | None = None,
    ):
        self.cache_reader = cache_reader or _default_cache_reader
        self.cache_writer = cache_writer or _default_cache_writer
        self.live_fetcher = live_fetcher or _default_live_fetcher
        # ET-pinned: server runs UTC, date.today() can run a day
        # ahead of the trading calendar near midnight ET.
        self._today = today or et_today

    def get_price_history(self, ticker: str, period: str) -> PriceHistory:
        clean = str(ticker).strip().upper()
        today = self._today()
        window_start = today - timedelta(days=PERIOD_DAYS.get(period, 366))

        cached = self._read_cache(clean)
        cached_window = self._clip(cached, window_start)

        if self._cache_is_sufficient(cached, cached_window, window_start, today):
            return self._result(clean, cached_window, "cache", today)

        live, provider = self._fetch_live(clean, period)
        if live is not None and not live.empty:
            self._write_through(clean, cached, live)
            source = f"live:{provider}" if provider else "live"
            return self._result(clean, self._clip(live, window_start), source, today)

        # Degraded: live failed/empty. Stale cache beats no data.
        if not cached_window.empty:
            return self._result(clean, cached_window, "cache", today, force_stale=True)
        if not cached.empty:
            return self._result(clean, cached, "cache", today, force_stale=True)

        return PriceHistory(
            ticker=clean,
            data=pd.DataFrame(columns=STANDARD_COLUMNS),
            source="none",
            as_of=None,
            fetched_at=datetime.now(timezone.utc),
            stale=True,
            rows=0,
        )

    # -- internals -----------------------------------------------------

    def _read_cache(self, ticker: str) -> pd.DataFrame:
        try:
            return cached_rows_to_frame(self.cache_reader(ticker) or [])
        except Exception:
            return pd.DataFrame(columns=STANDARD_COLUMNS)

    def _fetch_live(self, ticker: str, period: str):
        """Return (frame|None, provider|None).

        Injected fetchers may return a bare frame (provider unknown,
        source "live") or a (frame, provider) tuple.
        """
        try:
            fetched = self.live_fetcher(ticker, period)
        except Exception:
            return None, None
        if isinstance(fetched, tuple):
            frame, provider = fetched
        else:
            frame, provider = fetched, None
        if frame is None or frame.empty:
            return None, None
        try:
            frame = frame.copy()
            frame["Date"] = pd.to_datetime(frame["Date"], errors="coerce")
            if getattr(frame["Date"].dt, "tz", None) is not None:
                frame["Date"] = frame["Date"].dt.tz_localize(None)
            frame = frame.dropna(subset=["Date", "Close"])
            return frame.sort_values("Date").reset_index(drop=True), provider
        except Exception:
            return None, None

    def _write_through(
        self, ticker: str, cached: pd.DataFrame, live: pd.DataFrame
    ) -> None:
        try:
            if cached.empty:
                merged = live
            else:
                merged = (
                    pd.concat([cached, live], ignore_index=True)
                    .drop_duplicates(subset=["Date"], keep="last")
                    .sort_values("Date")
                    .reset_index(drop=True)
                )
            self.cache_writer(ticker, merged)
        except Exception:
            pass  # Write-through failure never fails the read.

    @staticmethod
    def _clip(frame: pd.DataFrame, window_start: date) -> pd.DataFrame:
        if frame.empty:
            return frame
        mask = frame["Date"] >= pd.Timestamp(window_start)
        return frame[mask].reset_index(drop=True)

    @staticmethod
    def _cache_is_sufficient(
        cached: pd.DataFrame,
        cached_window: pd.DataFrame,
        window_start: date,
        today: date,
    ) -> bool:
        if cached_window.empty:
            return False
        newest = cached["Date"].max().date()
        if (today - newest).days > STALE_AFTER_DAYS:
            return False
        earliest = cached["Date"].min().date()
        if earliest > window_start + timedelta(days=COVERAGE_GRACE_DAYS):
            return False  # Coverage gap: try live for earlier bars.
        return True

    @staticmethod
    def _result(
        ticker: str,
        frame: pd.DataFrame,
        source: str,
        today: date,
        force_stale: bool = False,
    ) -> PriceHistory:
        as_of = frame["Date"].max().date() if not frame.empty else None
        stale = force_stale or (
            as_of is None or (today - as_of).days > STALE_AFTER_DAYS
        )
        return PriceHistory(
            ticker=ticker,
            data=frame,
            source=source,
            as_of=as_of,
            fetched_at=datetime.now(timezone.utc),
            stale=stale,
            rows=len(frame),
        )


_default_gateway = MarketDataGateway()


def get_price_history(ticker: str, period: str) -> PriceHistory:
    """Convenience wrapper using the default (DB + failover) gateway."""
    return _default_gateway.get_price_history(ticker, period)
