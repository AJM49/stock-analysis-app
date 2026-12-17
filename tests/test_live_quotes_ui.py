"""Phase 1 Sprint 2: live-quote UI overlay helpers. No network."""
from datetime import date, datetime, timezone
from unittest.mock import Mock, patch

import pandas as pd

from services.quote_service import Quote
from ui.live_quotes import (
    PROVISIONAL_LABEL,
    add_live_quote_columns,
    chart_frame,
    fetch_quotes,
    provisional_bar,
    quote_display,
    quotes_allowed,
)

TODAY = date(2026, 12, 17)  # Thursday


def make_quote(state="open", as_of=None, price=137.77, change_pct=11.75):
    return Quote(
        ticker="NVDA", price=price, prev_close=123.28,
        change=14.49, change_pct=change_pct,
        open=125.0, high=139.0, low=124.0,
        as_of_utc=as_of or datetime(2026, 12, 17, 18, 0, tzinfo=timezone.utc),
        source="Finnhub", delay_label="may be delayed", market_state=state,
    )


def history(last="2026-12-16"):
    return pd.DataFrame({
        "Date": pd.to_datetime(["2026-12-15", last]),
        "Close": [120.0, 123.28],
    })


# -- access policy -------------------------------------------------------

def test_demo_gets_no_quotes_and_no_provider_call():
    fetcher = Mock(return_value={"NVDA": make_quote()})
    assert fetch_quotes(["NVDA"], mode="demo", fetcher=fetcher) == {}
    fetcher.assert_not_called()
    assert not quotes_allowed("demo")
    assert quotes_allowed("owner")
    assert not quotes_allowed("unconfigured")  # auto-fetch needs verified owner


def test_fetch_quotes_batches_once_and_dedupes():
    fetcher = Mock(return_value={"NVDA": make_quote(), "AAPL": make_quote()})
    result = fetch_quotes(["nvda", "NVDA", "AAPL"], mode="owner", fetcher=fetcher)
    fetcher.assert_called_once_with(["NVDA", "AAPL"])
    assert set(result) == {"NVDA", "AAPL"}


def test_fetch_quotes_never_raises():
    def boom(tickers):
        raise RuntimeError("provider down")
    assert fetch_quotes(["NVDA"], mode="owner", fetcher=boom) == {}


# -- provisional bar -----------------------------------------------------

def test_provisional_bar_open_and_after_today():
    for state in ("open", "after"):
        bar = provisional_bar(make_quote(state=state), history(), today=TODAY)
        assert bar["Date"] == pd.Timestamp(TODAY)
        assert (bar["Open"], bar["High"], bar["Low"], bar["Close"]) == (
            125.0, 139.0, 124.0, 137.77)


def test_no_provisional_when_final_bar_exists():
    assert provisional_bar(make_quote(), history("2026-12-17"), today=TODAY) is None


def test_no_provisional_pre_closed_or_stale_quote():
    assert provisional_bar(make_quote(state="pre"), history(), today=TODAY) is None
    assert provisional_bar(make_quote(state="closed"), history(), today=TODAY) is None
    yesterday = make_quote(as_of=datetime(2026, 12, 16, 21, 0, tzinfo=timezone.utc))
    assert provisional_bar(yesterday, history(), today=TODAY) is None
    assert provisional_bar(None, history(), today=TODAY) is None


def test_provisional_ohlc_falls_back_to_price_and_clamps():
    quote = make_quote()
    quote = Quote(**{**quote.__dict__, "open": None, "high": 130.0, "low": 140.0})
    bar = provisional_bar(quote, history(), today=TODAY)
    assert bar["Open"] == 137.77
    assert bar["High"] >= bar["Close"] >= bar["Low"]


def test_chart_frame_overlay_segment_and_no_mutation():
    original = history()
    frame, bar = chart_frame(original, make_quote(), today=TODAY)
    assert bar is not None
    assert list(frame.columns) == ["Close", PROVISIONAL_LABEL]
    overlay = frame[PROVISIONAL_LABEL].dropna()
    assert list(overlay) == [123.28, 137.77]  # last close -> today quote
    assert frame["Close"].dropna().iloc[-1] == 123.28
    assert len(original) == 2 and PROVISIONAL_LABEL not in original.columns


def test_chart_frame_without_quote_is_plain_close():
    frame, bar = chart_frame(history(), None, today=TODAY)
    assert bar is None and list(frame.columns) == ["Close"]


def test_overlay_never_writes_cache():
    with patch("db.queries.save_market_data_cache") as writer:
        chart_frame(history(), make_quote(), today=TODAY)
        provisional_bar(make_quote(), history(), today=TODAY)
    writer.assert_not_called()


# -- labels / display ----------------------------------------------------

def test_quote_display_live_delayed_and_fallback():
    now = datetime(2026, 12, 17, 18, 1, tzinfo=timezone.utc)
    price, delta, label = quote_display(make_quote(), date(2026, 12, 16), now_utc=now)
    assert price == "$137.77" and delta == "+11.75% today"
    assert label.startswith("Live quote")
    after = make_quote(state="after")
    _, _, label = quote_display(after, date(2026, 12, 16), now_utc=now)
    assert label.startswith("Delayed quote")
    price, delta, label = quote_display(None, date(2026, 12, 16), now_utc=now)
    assert price == "N/A" and delta is None
    assert label == "Last close (2026-12-16)"


# -- positions enrichment ------------------------------------------------

def positions():
    return pd.DataFrame({
        "Ticker": ["NVDA", "AAPL", "NVDA"],
        "Current Price": [123.28, 327.02, 123.28],
        "Price Date": ["2026-12-16", "2026-12-16", "2026-12-16"],
    })


def test_add_columns_one_batch_call_math_untouched():
    fetcher = Mock(return_value={"NVDA": make_quote()})
    result = add_live_quote_columns(positions(), mode="owner", fetcher=fetcher)
    fetcher.assert_called_once_with(["NVDA", "AAPL"])
    assert list(result["Current Price"]) == [123.28, 327.02, 123.28]
    assert result["Live Price"].iloc[0] == 137.77
    assert pd.isna(result["Live Price"].iloc[1])  # quote missing -> empty
    assert result["Quote"].iloc[1] == "Last close (2026-12-16)"


def test_add_columns_demo_labels_last_close_no_fetch():
    fetcher = Mock(return_value={"NVDA": make_quote()})
    result = add_live_quote_columns(positions(), mode="demo", fetcher=fetcher)
    fetcher.assert_not_called()
    assert result["Live Price"].isna().all()
    assert set(result["Quote"]) == {"Last close (2026-12-16)"}
