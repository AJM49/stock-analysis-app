"""Daily-bars providers with failover: yfinance -> Alpha Vantage -> Stooq.

The gateway's live fetcher used to be yfinance alone; Yahoo is
unofficial and can rate-limit or break without notice. This chain
only spends Alpha Vantage quota (free tier 25 calls/day, shared with
the nightly refresh) when yfinance fails or returns nothing, caps
in-process AV use well under the free limit, and falls through to
Stooq's keyless CSV as last resort.

Every provider returns the standard schema (Date/Open/High/Low/
Close/Volume) or an empty frame. Nothing here raises.
"""
from __future__ import annotations

import io
import logging
import os
import threading
from datetime import date
from typing import Callable

import pandas as pd
import requests

from core.market_clock import et_today
from services.market_data_gateway import (
    STANDARD_COLUMNS,
    normalize_yfinance_history,
)

logger = logging.getLogger(__name__)

ALPHA_VANTAGE_URL = "https://www.alphavantage.co/query"
STOOQ_URL = "https://stooq.com/q/d/l/"

# Free tier is 25/day and the nightly refresh draws on the same key;
# cap gateway failover use at 10/day per process so a Yahoo outage
# cannot starve the refresh. In-process only: a restart resets it,
# which is acceptable at this scale and documented.
ALPHA_VANTAGE_DAILY_CAP = 10

_av_lock = threading.Lock()
_av_usage: dict[date, int] = {}


def get_alpha_vantage_key() -> str | None:
    """Same pattern as quote_service: st.secrets, then env."""
    api_key = None
    try:
        import streamlit as st

        api_key = st.secrets.get("ALPHA_VANTAGE_API_KEY")
    except Exception:
        api_key = None
    if not api_key:
        api_key = os.getenv("ALPHA_VANTAGE_API_KEY")
    if not api_key:
        return None
    return str(api_key).strip() or None


def alpha_vantage_calls_today(today: date | None = None) -> int:
    with _av_lock:
        return _av_usage.get(today or et_today(), 0)


def _reserve_alpha_vantage_call(today: date) -> bool:
    """Atomically count one AV call if under the daily cap."""
    with _av_lock:
        used = _av_usage.get(today, 0)
        if used >= ALPHA_VANTAGE_DAILY_CAP:
            return False
        _av_usage[today] = used + 1
        return True


def _empty() -> pd.DataFrame:
    return pd.DataFrame(columns=STANDARD_COLUMNS)


def _normalize(frame: pd.DataFrame) -> pd.DataFrame:
    if frame is None or frame.empty:
        return _empty()
    out = frame.copy()
    for column in STANDARD_COLUMNS:
        if column not in out.columns:
            return _empty()
    out = out[STANDARD_COLUMNS]
    out["Date"] = pd.to_datetime(out["Date"], errors="coerce")
    if getattr(out["Date"].dt, "tz", None) is not None:
        out["Date"] = out["Date"].dt.tz_localize(None)
    for column in ["Open", "High", "Low", "Close", "Volume"]:
        out[column] = pd.to_numeric(out[column], errors="coerce")
    out = out.dropna(subset=["Date", "Close"])
    out = out[out["Close"] > 0]
    return out.sort_values("Date").reset_index(drop=True)


def fetch_yfinance_bars(ticker: str, period: str) -> pd.DataFrame:
    import yfinance as yf

    history = yf.Ticker(ticker).history(period=period)
    return normalize_yfinance_history(history)


def parse_alpha_vantage_daily(data: dict) -> pd.DataFrame:
    series = (data or {}).get("Time Series (Daily)")
    if not series:
        # Error/Information/Note payloads land here: quota or bad
        # symbol. Empty frame -> chain falls through to Stooq.
        return _empty()
    rows = [
        {
            "Date": day,
            "Open": values.get("1. open"),
            "High": values.get("2. high"),
            "Low": values.get("3. low"),
            "Close": values.get("4. close"),
            "Volume": values.get("5. volume"),
        }
        for day, values in series.items()
    ]
    return _normalize(pd.DataFrame(rows))


def fetch_alpha_vantage_bars(
    ticker: str,
    period: str,
    *,
    http_get: Callable = requests.get,
    api_key: str | None = None,
    today: date | None = None,
) -> pd.DataFrame:
    key = api_key if api_key is not None else get_alpha_vantage_key()
    if not key:
        logger.warning("bars failover: no Alpha Vantage key, skipping")
        return _empty()
    day = today or et_today()
    if not _reserve_alpha_vantage_call(day):
        logger.warning(
            "bars failover: Alpha Vantage daily cap %s reached, skipping %s",
            ALPHA_VANTAGE_DAILY_CAP, ticker,
        )
        return _empty()
    # compact = latest 100 bars (enough for 6mo); longer windows ask
    # for full history and fall through to Stooq if the plan refuses.
    outputsize = "compact" if period == "6mo" else "full"
    logger.info(
        "bars failover: Alpha Vantage call %s/%s for %s (%s)",
        alpha_vantage_calls_today(day), ALPHA_VANTAGE_DAILY_CAP,
        ticker, outputsize,
    )
    response = http_get(
        ALPHA_VANTAGE_URL,
        params={
            "function": "TIME_SERIES_DAILY",
            "symbol": ticker,
            "outputsize": outputsize,
            "apikey": key,
        },
        timeout=15,
    )
    response.raise_for_status()
    return parse_alpha_vantage_daily(response.json())


def stooq_symbol(ticker: str) -> str:
    # Stooq: lowercase, .us suffix, share classes hyphenated (BRK-B).
    return ticker.strip().lower().replace(".", "-") + ".us"


def parse_stooq_csv(text: str) -> pd.DataFrame:
    if not text or "Date" not in text.splitlines()[0]:
        return _empty()
    try:
        frame = pd.read_csv(io.StringIO(text))
    except Exception:
        return _empty()
    return _normalize(frame)


def fetch_stooq_bars(
    ticker: str,
    period: str,
    *,
    http_get: Callable = requests.get,
) -> pd.DataFrame:
    response = http_get(
        STOOQ_URL,
        params={"s": stooq_symbol(ticker), "i": "d"},
        timeout=15,
    )
    response.raise_for_status()
    return parse_stooq_csv(response.text)


# (provider label, fetcher) in failover order.
DEFAULT_CHAIN: list[tuple[str, Callable[[str, str], pd.DataFrame]]] = [
    ("yfinance", fetch_yfinance_bars),
    ("alpha_vantage", fetch_alpha_vantage_bars),
    ("stooq", fetch_stooq_bars),
]


def fetch_bars_with_failover(
    ticker: str,
    period: str,
    chain: list[tuple[str, Callable[[str, str], pd.DataFrame]]] | None = None,
) -> tuple[pd.DataFrame, str | None]:
    """Try each provider in order; first non-empty frame wins.

    Returns (frame, provider_label); (empty, None) if all fail.
    Never raises. Alpha Vantage is only reached when yfinance
    failed/empty, which is the quota guard.
    """
    for label, fetcher in chain or DEFAULT_CHAIN:
        try:
            frame = fetcher(ticker, period)
        except Exception as error:
            logger.warning(
                "bars failover: %s failed for %s: %s", label, ticker, error
            )
            continue
        if frame is not None and not frame.empty:
            if label != "yfinance":
                logger.warning(
                    "bars failover: %s served %s (%s bars) after "
                    "primary failure", label, ticker, len(frame),
                )
            return frame, label
        logger.warning(
            "bars failover: %s returned no bars for %s", label, ticker
        )
    return _empty(), None
