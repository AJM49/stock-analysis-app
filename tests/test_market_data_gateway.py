from __future__ import annotations

from datetime import date, timedelta
from types import SimpleNamespace

import pandas as pd

from services.market_data_gateway import MarketDataGateway

TODAY = date(2026, 12, 14)  # Monday; Friday close = 2026-12-11


def make_frame(end: date, days: int) -> pd.DataFrame:
    dates = pd.date_range(end - timedelta(days=days - 1), periods=days, freq="D")
    return pd.DataFrame(
        {
            "Date": dates,
            "Open": 100.0,
            "High": 101.0,
            "Low": 99.0,
            "Close": [100.0 + i for i in range(days)],
            "Volume": 1_000_000,
        }
    )


def rows_from(frame: pd.DataFrame) -> list[SimpleNamespace]:
    return [
        SimpleNamespace(
            price_date=row.Date.date(),
            open_price=row.Open,
            high_price=row.High,
            low_price=row.Low,
            close_price=row.Close,
            volume=row.Volume,
        )
        for row in frame.itertuples()
    ]


def gateway(cache_frame=None, live_frame=None, live_error=False, writer=None):
    calls = {"live": 0, "writes": []}

    def reader(ticker):
        return rows_from(cache_frame) if cache_frame is not None else []

    def fetcher(ticker, period):
        calls["live"] += 1
        if live_error:
            raise RuntimeError("provider down")
        return live_frame if live_frame is not None else pd.DataFrame()

    def default_writer(ticker, frame):
        calls["writes"].append((ticker, frame))
        return True, "ok"

    gw = MarketDataGateway(
        cache_reader=reader,
        cache_writer=writer or default_writer,
        live_fetcher=fetcher,
        today=lambda: TODAY,
    )
    return gw, calls


def test_fresh_cache_hit_skips_live():
    cache = make_frame(date(2026, 12, 11), 400)  # covers 1y, fresh
    gw, calls = gateway(cache_frame=cache)
    result = gw.get_price_history("AAPL", "1y")
    assert result.source == "cache"
    assert result.stale is False
    assert result.as_of == date(2026, 12, 11)
    assert calls["live"] == 0
    assert result.rows == len(result.data)


def test_stale_cache_fetches_live_and_writes_through_merged():
    cache = make_frame(date(2026, 12, 1), 800)  # stale, long history
    live = make_frame(date(2026, 12, 11), 366)
    gw, calls = gateway(cache_frame=cache, live_frame=live)
    result = gw.get_price_history("AAPL", "1y")
    assert result.source == "live"
    assert result.stale is False
    assert calls["live"] == 1
    assert len(calls["writes"]) == 1
    written = calls["writes"][0][1]
    # Merge preserves pre-window cached bars (writer replaces all rows).
    assert written["Date"].min() == cache["Date"].min()
    assert written["Date"].max() == live["Date"].max()


def test_live_failure_returns_stale_cache():
    cache = make_frame(date(2026, 11, 20), 400)
    gw, _ = gateway(cache_frame=cache, live_error=True)
    result = gw.get_price_history("AAPL", "1y")
    assert result.source == "cache"
    assert result.stale is True
    assert not result.data.empty


def test_both_empty_returns_none_source():
    gw, _ = gateway(cache_frame=None, live_error=True)
    result = gw.get_price_history("ZZZZ", "1y")
    assert result.source == "none"
    assert result.data.empty
    assert result.as_of is None
    assert result.stale is True
    assert result.rows == 0


def test_period_clipping():
    cache = make_frame(date(2026, 12, 11), 900)
    gw, calls = gateway(cache_frame=cache)
    result = gw.get_price_history("AAPL", "6mo")
    assert result.source == "cache"
    assert result.data["Date"].min() >= pd.Timestamp(TODAY - timedelta(days=183))
    assert calls["live"] == 0


def test_coverage_gap_triggers_live():
    cache = make_frame(date(2026, 12, 11), 60)  # fresh but only 60 days
    live = make_frame(date(2026, 12, 11), 366)
    gw, calls = gateway(cache_frame=cache, live_frame=live)
    result = gw.get_price_history("AAPL", "1y")
    assert calls["live"] == 1
    assert result.source == "live"
    assert result.rows > 300


def test_writer_failure_ignored():
    def bad_writer(ticker, frame):
        raise RuntimeError("db down")

    live = make_frame(date(2026, 12, 11), 366)
    gw, _ = gateway(cache_frame=None, live_frame=live, writer=bad_writer)
    result = gw.get_price_history("AAPL", "1y")
    assert result.source == "live"
    assert not result.data.empty


def test_cache_reader_failure_falls_to_live():
    def bad_reader(ticker):
        raise RuntimeError("db down")

    live = make_frame(date(2026, 12, 11), 366)
    gw = MarketDataGateway(
        cache_reader=bad_reader,
        cache_writer=lambda t, f: (True, "ok"),
        live_fetcher=lambda t, p: live,
        today=lambda: TODAY,
    )
    result = gw.get_price_history("AAPL", "1y")
    assert result.source == "live"
