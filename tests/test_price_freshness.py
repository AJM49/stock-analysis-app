from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import pandas as pd
import pytest
from streamlit.testing.v1 import AppTest

import controllers.stock_controller as stock_controller
import database
import portfolio
from core.price_freshness import latest_dated_close
from ui.portfolio_views import format_portfolio_dataframe


def test_latest_valid_dated_close_and_historical_label():
    history = pd.DataFrame(
        {"Date": ["2026-09-30", "2026-12-10", "bad", "2026-02-01"],
         "Close": pd.Series([200, pd.NA, 42, 100], dtype="Float64")}
    )
    assert latest_dated_close(history, today=date(2026, 12, 11)) == (
        200, date(2026, 9, 30), "Historical close"
    )
    history.loc[1, "Close"] = 220
    assert latest_dated_close(history, today=date(2026, 12, 11)) == (
        220, date(2026, 12, 10), "Recent daily close"
    )


@pytest.mark.parametrize("price", [0, -1, float("inf"), None])
def test_invalid_prices_are_not_displayed(price):
    frame = pd.DataFrame({"Date": ["2026-12-10"], "Close": [price]})
    assert latest_dated_close(frame, today=date(2026, 12, 11)) == (
        None, None, "Unavailable"
    )


def test_missing_portfolio_prices_are_not_zero_or_a_loss(monkeypatch):
    rows = [SimpleNamespace(ticker=ticker, shares=2, buy_price=10) for ticker in ("AAPL", "MSFT")]
    # Relative to today: a fixed quote date ages into "Historical close" and
    # this test starts failing on the calendar, not on a code change.
    quote_date = datetime.now(UTC).date() - timedelta(days=1)
    quotes = {"AAPL": (20, quote_date)}
    monkeypatch.setattr(portfolio, "get_latest_cached_closes", lambda *_, **__: quotes)
    result = portfolio.build_portfolio_dataframe(rows)
    assert portfolio.missing_portfolio_prices(result).tolist() == [False, True]
    assert pd.isna(result.at[1, "Current Value"])
    assert pd.isna(result.at[1, "Gain/Loss"])
    assert result["Allocation %"].isna().all()
    display = format_portfolio_dataframe(result)
    assert display.at[1, "Current Price"] == "N/A"
    assert display.at[0, "Price Date"] == quote_date.isoformat()


def test_dashboard_keeps_cache_on_quota_and_flags_historical_valuation(monkeypatch):
    monkeypatch.setattr(database, "get_portfolio_positions", lambda: [])
    monkeypatch.setattr(database, "get_portfolio_snapshots", lambda **_: [])
    history = pd.DataFrame({
        "Date": pd.to_datetime(["2020-09-29", "2020-09-30"]),
        "Open": [198, 200], "High": [202, 203], "Low": [195, 196],
        "Close": [199, 201], "Adjusted Close": [199, 201], "Volume": [10, 12]
    })
    mock_load = Mock(return_value=SimpleNamespace(
        info={"longName": "Apple Inc."}, history=history,
        error_message=None, is_quota_error=False,
    ))
    monkeypatch.setattr(stock_controller, "load_stock_dashboard_data", mock_load)
    refresh = Mock(return_value=(pd.DataFrame(), "Market data provider limit reached."))
    monkeypatch.setattr(stock_controller, "refresh_daily_prices", refresh)

    app = AppTest.from_file(Path(__file__).resolve().parents[1] / "stock_app.py", default_timeout=10).run()
    assert not app.exception
    assert any("Source: Neon cache | Trading date: 2020-09-30 | Historical" in c.value for c in app.caption)
    assert any("No current price available for AAPL" in w.value for w in app.warning)
    assert any(m.label == "Calculated trailing P/E" and m.value == "N/A" for m in app.metric)
    refresh.assert_not_called()

    next(c for c in app.checkbox if c.label == "Use cached data only").uncheck().run()
    refresh.assert_not_called()
    next(b for b in app.button if b.label == "Refresh AAPL daily prices").click().run()
    assert not app.exception
    refresh.assert_called_once_with("AAPL", "6mo")
    assert any("AAPL refresh failed:" in w.value and "quota" in w.value for w in app.warning)
    assert any("Trading date: 2020-09-30" in c.value for c in app.caption)
    assert mock_load.call_args.kwargs == {"cache_only": True}

    newer_history = history.copy()
    newer_history["Date"] = pd.to_datetime(["2026-12-01", "2026-12-02"])
    refresh.return_value = (newer_history, None)
    next(b for b in app.button if b.label == "Refresh AAPL daily prices").click().run()
    assert not app.exception and not app.error
    assert any("Source: Alpha Vantage | Trading date: 2026-12-02" in c.value for c in app.caption)


def test_refresh_invalidates_selected_ticker_reads_only(monkeypatch):
    request = Mock(return_value=(pd.DataFrame({"Close": [100]}), None))
    latest = Mock()
    monkeypatch.setattr(stock_controller, "get_stock_data", request)
    monkeypatch.setattr(stock_controller, "get_current_price", latest)
    stock_controller.refresh_daily_prices("AAPL", "6mo")
    request.assert_called_once_with("AAPL", "6mo", force_refresh=True)
    request.clear.assert_any_call("AAPL", "6mo", force_refresh=False, cache_only=True)
    request.clear.assert_any_call("AAPL", cache_only=True)
    assert all(call.args[0] == "AAPL" for call in request.clear.call_args_list)
    latest.clear.assert_called_once_with("AAPL")


def test_refresh_company_fundamentals_saves_valid_provider_overview(monkeypatch):
    fetch = Mock(return_value=({"eps": 4.2}, None))
    save = Mock(return_value=(True, "saved"))
    monkeypatch.setattr(stock_controller, "fetch_alpha_vantage_company_overview", fetch)
    monkeypatch.setattr(stock_controller, "save_company_profile_cache", save)
    assert stock_controller.refresh_company_fundamentals("AAPL") is None
    save.assert_called_once_with("AAPL", {"eps": 4.2})
    fetch.return_value = ({}, "Company overview request timed out.")
    assert stock_controller.refresh_company_fundamentals("AAPL") == "Company overview request timed out."
    save.assert_called_once()
