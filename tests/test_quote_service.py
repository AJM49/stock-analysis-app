"""Phase 1 Sprint 1: market clock, quote service, freshness labels.

No live network: provider fetchers are injected fakes, HTTP is mocked.
"""
from datetime import date, datetime, timezone
from unittest.mock import Mock, patch

import pytest

from core.market_clock import (
    calendar_covers,
    et_today,
    is_trading_day,
    last_completed_trading_day,
    market_state,
    next_trading_day,
    previous_trading_day,
    session_close,
)
from core.price_freshness import (
    describe_last_close,
    describe_price_source,
    describe_quote,
)
from services import quote_service
from services.quote_service import Quote, QuoteService


def utc(y, m, d, hh=0, mm=0):
    return datetime(y, m, d, hh, mm, tzinfo=timezone.utc)


# -- market clock -------------------------------------------------------


def test_et_today_is_not_server_utc_date():
    # 2026-12-18 02:00 UTC is still 2026-12-17 21:00 in New York.
    assert et_today(utc(2026, 12, 18, 2, 0)) == date(2026, 12, 17)
    assert et_today(utc(2026, 12, 18, 6, 0)) == date(2026, 12, 18)


def test_holidays_and_weekends_are_not_trading_days():
    assert not is_trading_day(date(2026, 12, 25))   # Christmas (Fri)
    assert not is_trading_day(date(2026, 7, 3))     # Independence observed
    assert not is_trading_day(date(2027, 12, 24))   # Christmas observed
    assert not is_trading_day(date(2026, 12, 19))   # Saturday
    assert is_trading_day(date(2026, 12, 17))       # Thursday
    assert is_trading_day(date(2026, 12, 31))       # NYE trades full day


def test_early_closes():
    from datetime import time

    assert session_close(date(2026, 12, 24)) == time(13, 0)
    assert session_close(date(2026, 11, 27)) == time(13, 0)
    assert session_close(date(2027, 11, 26)) == time(13, 0)
    # 2027 Christmas Eve is the observed holiday: no half day before it.
    assert session_close(date(2027, 12, 23)) == time(16, 0)
    assert session_close(date(2026, 12, 17)) == time(16, 0)


def test_market_states_regular_day_winter():
    # Thu 2026-12-17, EST = UTC-5.
    assert market_state(utc(2026, 12, 17, 12, 0)) == "pre"     # 7:00 ET
    assert market_state(utc(2026, 12, 17, 15, 0)) == "open"    # 10:00 ET
    assert market_state(utc(2026, 12, 17, 22, 0)) == "after"   # 17:00 ET
    assert market_state(utc(2026, 12, 18, 2, 0)) == "closed"   # 21:00 ET
    assert market_state(utc(2026, 12, 17, 6, 0)) == "closed"   # 1:00 ET


def test_market_state_dst_summer():
    # Thu 2026-07-02, EDT = UTC-4: 13:30 UTC = 9:30 ET open.
    assert market_state(utc(2026, 7, 2, 13, 29)) == "pre"
    assert market_state(utc(2026, 7, 2, 13, 30)) == "open"
    # Same UTC time in winter is 8:30 ET, still pre.
    assert market_state(utc(2026, 12, 17, 13, 30)) == "pre"


def test_market_state_holiday_and_early_close():
    assert market_state(utc(2026, 12, 25, 15, 0)) == "closed"  # Christmas
    # Christmas Eve 2026: 17:00 UTC = 12:00 ET open; 19:00 UTC = 14:00 ET after.
    assert market_state(utc(2026, 12, 24, 17, 0)) == "open"
    assert market_state(utc(2026, 12, 24, 19, 0)) == "after"
    # Weekend.
    assert market_state(utc(2026, 12, 19, 15, 0)) == "closed"


def test_trading_day_navigation_over_holidays():
    assert next_trading_day(date(2026, 12, 24)) == date(2026, 12, 28)
    assert previous_trading_day(date(2026, 12, 28)) == date(2026, 12, 24)
    assert next_trading_day(date(2026, 12, 31)) == date(2027, 1, 4)


def test_last_completed_trading_day():
    # Thu 2026-12-17 15:00 UTC = 10:00 ET, session running: yesterday's bar.
    assert last_completed_trading_day(utc(2026, 12, 17, 15, 0)) == date(2026, 12, 16)
    # 22:00 UTC = 17:00 ET, after close: today's bar is final.
    assert last_completed_trading_day(utc(2026, 12, 17, 22, 0)) == date(2026, 12, 17)
    # Saturday: Friday's bar.
    assert last_completed_trading_day(utc(2026, 12, 19, 15, 0)) == date(2026, 12, 18)


def test_calendar_coverage_flag():
    assert calendar_covers(date(2026, 6, 1))
    assert calendar_covers(date(2027, 6, 1))
    assert not calendar_covers(date(2028, 6, 1))


# -- quote service ------------------------------------------------------


def make_quote(ticker="NVDA", price=180.0, source="Finnhub"):
    return Quote(
        ticker=ticker, price=price, prev_close=175.0,
        change=price - 175.0, change_pct=(price - 175.0) / 175.0 * 100,
        open=176.0, high=181.0, low=174.0,
        as_of_utc=datetime.now(timezone.utc), source=source,
        delay_label="may be delayed", market_state="open",
    )


class FakeClock:
    def __init__(self):
        self.now = 1000.0

    def __call__(self):
        return self.now


def test_ttl_cache_coalesces_repeat_calls():
    calls = []
    clock = FakeClock()
    service = QuoteService(
        finnhub_fetcher=lambda t: calls.append(t) or make_quote(t),
        yfinance_fetcher=lambda t: None,
        ttl_seconds=30, clock=clock,
    )
    assert service.get_quote("NVDA").price == 180.0
    assert service.get_quote("nvda").price == 180.0  # cached, case-folded
    assert calls == ["NVDA"]
    clock.now += 31  # past TTL: refetch
    service.get_quote("NVDA")
    assert calls == ["NVDA", "NVDA"]


def test_batch_dedupes_and_skips_invalid():
    calls = []
    service = QuoteService(
        finnhub_fetcher=lambda t: calls.append(t) or make_quote(t),
        yfinance_fetcher=lambda t: None,
    )
    result = service.get_quotes(["NVDA", "nvda", "AAPL", "", "BAD TICKER!", "NVDA"])
    assert sorted(result) == ["AAPL", "NVDA"]
    assert sorted(calls) == ["AAPL", "NVDA"]


def test_fallback_chain_finnhub_then_yfinance_then_none():
    service = QuoteService(
        finnhub_fetcher=lambda t: None,
        yfinance_fetcher=lambda t: make_quote(t, source="Yahoo Finance"),
    )
    assert service.get_quote("NVDA").source == "Yahoo Finance"

    service = QuoteService(
        finnhub_fetcher=Mock(side_effect=RuntimeError("boom")),
        yfinance_fetcher=Mock(side_effect=ValueError("boom")),
    )
    assert service.get_quote("NVDA") is None  # never raises


def test_rate_cap_blocks_provider_and_serves_stale():
    calls = []
    clock = FakeClock()
    service = QuoteService(
        finnhub_fetcher=lambda t: calls.append(t) or make_quote(t),
        yfinance_fetcher=lambda t: None,
        ttl_seconds=30, max_calls_per_minute=2, clock=clock,
    )
    service.get_quotes(["AAA", "BBB"])
    clock.now += 31  # TTL expired but still inside the rate minute
    result = service.get_quotes(["AAA", "BBB", "CCC"])
    assert calls == ["AAA", "BBB"]          # cap blocked all refetches
    assert sorted(result) == ["AAA", "BBB"]  # stale served, CCC absent
    clock.now += 61  # rate window slides
    service.get_quote("CCC")
    assert calls == ["AAA", "BBB", "CCC"]


def test_quote_service_never_writes_market_cache():
    """Provisional quotes must not persist as daily bars."""
    with patch("database.save_market_data_cache") as save_cache, \
            patch("db.queries.save_market_data_cache") as save_queries:
        service = QuoteService(
            finnhub_fetcher=lambda t: make_quote(t),
            yfinance_fetcher=lambda t: None,
        )
        assert service.get_quote("NVDA") is not None
        save_cache.assert_not_called()
        save_queries.assert_not_called()
    # Structural guard: the module does not even import the cache writer.
    import inspect

    source = inspect.getsource(quote_service)
    assert "save_market_data_cache" not in source
    assert "save_company_profile" not in source


def test_finnhub_payload_parsing_and_zero_rejection(monkeypatch):
    monkeypatch.setenv("FINNHUB_API_KEY", "test-key")
    payload = {"c": 182.5, "pc": 175.0, "o": 176.0, "h": 183.0,
               "l": 174.5, "t": 1797520000}
    response = Mock(status_code=200)
    response.json.return_value = payload
    with patch.object(quote_service.requests, "get", return_value=response) as get:
        quote = quote_service._fetch_finnhub_quote("NVDA")
    assert quote.price == 182.5
    assert quote.prev_close == 175.0
    assert quote.change == pytest.approx(7.5)
    assert quote.change_pct == pytest.approx(7.5 / 175.0 * 100)
    assert quote.source == "Finnhub"
    assert get.call_args.kwargs["timeout"] == quote_service.HTTP_TIMEOUT_SECONDS
    assert get.call_args.kwargs["params"]["symbol"] == "NVDA"

    # Unknown symbol: Finnhub returns zeros -> rejected, fallback can run.
    response.json.return_value = {"c": 0, "pc": 0, "o": 0, "h": 0, "l": 0, "t": 0}
    with patch.object(quote_service.requests, "get", return_value=response):
        assert quote_service._fetch_finnhub_quote("ZZZZ") is None

    # HTTP error / exception -> None, never raises.
    response.status_code = 429
    with patch.object(quote_service.requests, "get", return_value=response):
        assert quote_service._fetch_finnhub_quote("NVDA") is None
    with patch.object(quote_service.requests, "get",
                      side_effect=quote_service.requests.Timeout()):
        assert quote_service._fetch_finnhub_quote("NVDA") is None


def test_finnhub_without_key_returns_none(monkeypatch):
    monkeypatch.delenv("FINNHUB_API_KEY", raising=False)
    with patch.object(quote_service.requests, "get") as get:
        # st.secrets in test env has no key; env cleared above.
        if quote_service.get_finnhub_key() is None:
            assert quote_service._fetch_finnhub_quote("NVDA") is None
            get.assert_not_called()


def test_yfinance_fallback_parsing():
    fake_fast = {"lastPrice": 150.0, "previousClose": 148.0,
                 "open": 149.0, "dayHigh": 151.0, "dayLow": 147.5}
    fake_ticker = Mock()
    fake_ticker.fast_info = fake_fast
    fake_yf = Mock()
    fake_yf.Ticker.return_value = fake_ticker
    with patch.dict("sys.modules", {"yfinance": fake_yf}):
        quote = quote_service._fetch_yfinance_quote("AAPL")
    assert quote.price == 150.0
    assert quote.source == "Yahoo Finance"
    assert quote.change_pct == pytest.approx(2.0 / 148.0 * 100)


# -- freshness labels ---------------------------------------------------


def test_describe_quote_live_vs_delayed():
    now = utc(2026, 12, 17, 15, 0)
    fresh = make_quote()
    object.__setattr__(fresh, "as_of_utc", utc(2026, 12, 17, 14, 59))
    assert describe_quote(fresh, now_utc=now).startswith("Live quote")
    assert "Finnhub" in describe_quote(fresh, now_utc=now)

    stale = make_quote()
    object.__setattr__(stale, "as_of_utc", utc(2026, 12, 17, 14, 30))
    assert describe_quote(stale, now_utc=now).startswith("Delayed quote")

    closed = make_quote()
    object.__setattr__(closed, "as_of_utc", utc(2026, 12, 17, 14, 59))
    object.__setattr__(closed, "market_state", "closed")
    assert describe_quote(closed, now_utc=now).startswith("Delayed quote")

    assert describe_quote(None, now_utc=now) == "Unavailable"


def test_describe_last_close_and_price_source_preference():
    assert describe_last_close(date(2026, 12, 16)) == "Last close (2026-12-16)"
    assert describe_last_close(None) == "Unavailable"
    now = utc(2026, 12, 17, 15, 0)
    assert describe_price_source(None, date(2026, 12, 16), now_utc=now) == \
        "Last close (2026-12-16)"
    assert describe_price_source(None, None, now_utc=now) == "Unavailable"
    quote = make_quote()
    object.__setattr__(quote, "as_of_utc", utc(2026, 12, 17, 14, 59))
    assert describe_price_source(quote, date(2026, 12, 16), now_utc=now) \
        .startswith("Live quote")


def test_gateway_defaults_to_et_today():
    from services.market_data_gateway import MarketDataGateway

    gateway = MarketDataGateway(
        cache_reader=lambda t: [], cache_writer=lambda t, f: None,
        live_fetcher=lambda t, p: None,
    )
    assert gateway._today is et_today
