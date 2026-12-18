"""Phase 5 Sprint 2: bars failover + data-quality checks.

Hermetic: HTTP mocked, no live network, no provider keys needed.
"""
from __future__ import annotations

from datetime import date, timedelta
from types import SimpleNamespace

import pandas as pd
import pytest

import services.bars_providers as bp
from scripts.refresh_market_cache import run_refresh
from services.data_quality import check_bars, stale_backlog, summarize_reports
from services.market_data_gateway import MarketDataGateway


def frame(closes, start=date(2026, 12, 7), volumes=None):
    # 2026-12-07 is a Monday; consecutive calendar days for simplicity
    # in failover tests, trading-day tests build explicit dates.
    dates = [start + timedelta(days=i) for i in range(len(closes))]
    return pd.DataFrame(
        {
            "Date": pd.to_datetime(dates),
            "Open": closes,
            "High": closes,
            "Low": closes,
            "Close": closes,
            "Volume": volumes or [1_000_000] * len(closes),
        }
    )


# -- failover chain ---------------------------------------------------

def test_failover_order_first_success_wins():
    calls = []

    def fail(label):
        def fetcher(ticker, period):
            calls.append(label)
            raise RuntimeError("down")
        return fetcher

    def ok(ticker, period):
        calls.append("stooq")
        return frame([100.0])

    chain = [("yfinance", fail("yfinance")),
             ("alpha_vantage", fail("alpha_vantage")),
             ("stooq", ok)]
    data, provider = bp.fetch_bars_with_failover("AAPL", "1y", chain=chain)
    assert provider == "stooq"
    assert not data.empty
    assert calls == ["yfinance", "alpha_vantage", "stooq"]


def test_failover_empty_primary_falls_through_and_av_not_called_on_success():
    calls = []

    def yf_ok(ticker, period):
        calls.append("yfinance")
        return frame([100.0])

    def av(ticker, period):  # pragma: no cover - must not run
        calls.append("alpha_vantage")
        return frame([101.0])

    data, provider = bp.fetch_bars_with_failover(
        "AAPL", "1y", chain=[("yfinance", yf_ok), ("alpha_vantage", av)]
    )
    assert provider == "yfinance"
    assert calls == ["yfinance"]  # quota guard: AV only on failure


def test_failover_all_fail_returns_empty_none():
    chain = [("yfinance", lambda t, p: pd.DataFrame()),
             ("stooq", lambda t, p: (_ for _ in ()).throw(OSError("x")))]
    data, provider = bp.fetch_bars_with_failover("ZZZZ", "1y", chain=chain)
    assert data.empty
    assert provider is None


def test_gateway_source_names_actual_provider():
    def fetcher(ticker, period):
        return frame([100.0] * 400, start=date(2025, 11, 1)), "stooq"

    gw = MarketDataGateway(
        cache_reader=lambda t: [],
        cache_writer=lambda t, f: (True, "ok"),
        live_fetcher=fetcher,
        today=lambda: date(2026, 12, 14),
    )
    result = gw.get_price_history("AAPL", "1y")
    assert result.source == "live:stooq"


# -- Alpha Vantage ----------------------------------------------------

AV_PAYLOAD = {
    "Time Series (Daily)": {
        "2026-12-11": {"1. open": "100", "2. high": "102",
                       "3. low": "99", "4. close": "101",
                       "5. volume": "12345"},
        "2026-12-10": {"1. open": "98", "2. high": "100",
                       "3. low": "97", "4. close": "99",
                       "5. volume": "10000"},
    }
}


class FakeResponse:
    def __init__(self, payload=None, text=""):
        self._payload = payload or {}
        self.text = text

    def raise_for_status(self):
        pass

    def json(self):
        return self._payload


@pytest.fixture(autouse=True)
def reset_av_usage():
    bp._av_usage.clear()
    yield
    bp._av_usage.clear()


def test_alpha_vantage_parse_and_call_counted():
    seen = {}

    def http_get(url, params=None, timeout=None):
        seen.update(params)
        return FakeResponse(AV_PAYLOAD)

    data = bp.fetch_alpha_vantage_bars(
        "AAPL", "6mo", http_get=http_get, api_key="test",
        today=date(2026, 12, 14),
    )
    assert list(data["Close"]) == [99.0, 101.0]  # sorted ascending
    assert seen["function"] == "TIME_SERIES_DAILY"
    assert seen["outputsize"] == "compact"
    assert bp.alpha_vantage_calls_today(date(2026, 12, 14)) == 1


def test_alpha_vantage_quota_payload_falls_through_empty():
    data = bp.parse_alpha_vantage_daily({"Information": "rate limit"})
    assert data.empty


def test_alpha_vantage_daily_cap_guard():
    calls = []

    def http_get(url, params=None, timeout=None):
        calls.append(1)
        return FakeResponse(AV_PAYLOAD)

    for _ in range(bp.ALPHA_VANTAGE_DAILY_CAP + 3):
        bp.fetch_alpha_vantage_bars(
            "AAPL", "6mo", http_get=http_get, api_key="test",
            today=date(2026, 12, 14),
        )
    assert len(calls) == bp.ALPHA_VANTAGE_DAILY_CAP


def test_alpha_vantage_no_key_no_call():
    def http_get(url, params=None, timeout=None):  # pragma: no cover
        raise AssertionError("must not call without key")

    data = bp.fetch_alpha_vantage_bars(
        "AAPL", "6mo", http_get=http_get, api_key="",
        today=date(2026, 12, 14),
    )
    assert data.empty


# -- Stooq --------------------------------------------------------------

STOOQ_CSV = (
    "Date,Open,High,Low,Close,Volume\n"
    "2026-12-10,98,100,97,99,10000\n"
    "2026-12-11,100,102,99,101,12345\n"
)


def test_stooq_parse_and_symbol():
    assert bp.stooq_symbol("BRK.B") == "brk-b.us"
    assert bp.stooq_symbol("AAPL") == "aapl.us"
    data = bp.parse_stooq_csv(STOOQ_CSV)
    assert list(data["Close"]) == [99.0, 101.0]
    assert bp.parse_stooq_csv("No data").empty
    assert bp.parse_stooq_csv("").empty


def test_stooq_fetch_uses_csv_endpoint():
    seen = {}

    def http_get(url, params=None, timeout=None):
        seen["url"] = url
        seen.update(params)
        return FakeResponse(text=STOOQ_CSV)

    data = bp.fetch_stooq_bars("AAPL", "5y", http_get=http_get)
    assert seen["s"] == "aapl.us"
    assert seen["i"] == "d"
    assert not data.empty


# -- data quality -------------------------------------------------------

def trading_frame():
    # Mon 2026-12-07 .. Fri 2026-12-11, all trading days.
    dates = pd.to_datetime(
        ["2026-12-07", "2026-12-08", "2026-12-09",
         "2026-12-10", "2026-12-11"]
    )
    return pd.DataFrame(
        {"Date": dates, "Open": 100.0, "High": 101.0, "Low": 99.0,
         "Close": [100.0, 101.0, 102.0, 103.0, 104.0],
         "Volume": 1_000_000}
    )


def test_dq_clean_frame():
    report = check_bars("AAPL", trading_frame())
    assert report.clean
    assert report.rows == 5


def test_dq_duplicate_and_nonpositive_and_zero_volume():
    data = trading_frame()
    data.loc[5] = data.loc[4]  # duplicate date
    data.loc[1, "Close"] = 0
    data.loc[2, "Volume"] = 0
    report = check_bars("AAPL", data)
    assert report.duplicate_dates == 1
    assert report.nonpositive_closes == 1
    assert report.zero_volume_days == 1
    assert not report.clean


def test_dq_large_jump_split_suspect():
    data = trading_frame()
    data.loc[3, "Close"] = 50.0  # ~-51% overnight
    data.loc[4, "Close"] = 51.0
    report = check_bars("AAPL", data)
    assert len(report.large_jumps) == 1
    assert report.large_jumps[0]["pct"] < -40


def test_dq_missing_trading_day_gap():
    data = trading_frame().drop(index=2)  # drop Wed 2026-12-09
    report = check_bars("AAPL", data)
    assert report.missing_trading_days == 1
    assert report.missing_examples == [date(2026, 12, 9)]


def test_dq_weekend_not_a_gap_and_never_raises():
    assert check_bars("AAPL", trading_frame()).missing_trading_days == 0
    assert check_bars("X", pd.DataFrame()).rows == 0
    assert check_bars("X", None).clean


def test_dq_summary_counts():
    bad = trading_frame()
    bad.loc[2, "Volume"] = 0
    summary = summarize_reports(
        [check_bars("AAPL", trading_frame()), check_bars("MSFT", bad)]
    )
    assert summary["tickers_checked"] == 2
    assert summary["tickers_flagged"] == 1
    assert summary["zero_volume_days"] == 1


def test_stale_backlog_visibility():
    summary = [
        {"ticker": "FRESH", "newest_date": date(2026, 12, 13)},
        {"ticker": "OLD", "newest_date": date(2026, 8, 1)},
        {"ticker": "OLDER", "newest_date": "2026-06-15"},
        {"ticker": "UNKNOWN", "newest_date": None},
    ]
    backlog = stale_backlog(summary, today=date(2026, 12, 14), stale_days=3)
    assert backlog["stale_count"] == 3
    assert backlog["total"] == 4
    assert backlog["oldest_ticker"] == "OLDER"
    assert backlog["oldest_date"] == date(2026, 6, 15)


def test_refresh_dq_report_only_never_blocks_save():
    bad = trading_frame()
    bad.loc[3, "Close"] = 50.0
    saved = []
    result = run_refresh(
        ["AAPL"],
        budget=5,
        fetch_fn=lambda s: (bad, None),
        save_fn=lambda s, h: saved.append(s) or (True, "ok"),
    )
    assert result["refreshed"] == ["AAPL"]  # flagged but still saved
    assert saved == ["AAPL"]
    assert len(result["data_quality"]) == 1
    assert not result["data_quality"][0].clean
