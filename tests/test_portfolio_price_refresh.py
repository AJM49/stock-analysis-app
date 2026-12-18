from datetime import UTC, date, datetime, timedelta
from types import SimpleNamespace
from unittest.mock import Mock

import pandas as pd
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from streamlit.testing.v1 import AppTest

import database
import portfolio
from services import portfolio_price_refresh as refresh
from ui import portfolio_price_panel as panel

TODAY = date(2026, 12, 12)


def positions(*tickers):
    return pd.DataFrame({
        "Ticker": list(tickers), "Price Status": ["Missing"] * len(tickers),
        "Price Issue": ["No cached quote"] * len(tickers),
        "Price Date": [None] * len(tickers),
    })


def history(day, price):
    return pd.DataFrame({"Date": [day.isoformat()], "Close": [price]})


def test_stale_quote_is_visible_by_date_but_omitted_from_totals(monkeypatch):
    stale = datetime.now(UTC).date() - timedelta(days=12)
    monkeypatch.setattr(portfolio, "get_latest_cached_closes",
                        lambda *_a, **_kw: {"AAPL": (120, stale)})
    rows = [SimpleNamespace(ticker="AAPL", shares=2, buy_price=100)]
    result = portfolio.build_portfolio_dataframe(rows)
    assert portfolio.missing_portfolio_prices(result).all()
    assert result.at[0, "Price Date"] == stale.isoformat()
    assert result.at[0, "Price Issue"] == "Stale cached quote"
    assert result[["Current Price", "Current Value", "Gain/Loss", "Allocation %"]].isna().all().all()


def test_batch_stops_at_quota_and_does_not_spend_on_covered_tickers(monkeypatch):
    frame = positions("MSFT", "AMD", "NVDA", "AAPL")
    frame.loc[0, "Price Status"] = "Recent daily close"
    fetch = Mock(side_effect=[(history(TODAY, 110), None), (None, "429 Client Error")])
    save = Mock()
    limited = Mock()
    monkeypatch.setattr(refresh, "fetch_alpha_vantage_daily_data", fetch)
    monkeypatch.setattr(refresh, "append_portfolio_prices", save)
    monkeypatch.setattr(refresh, "set_market_data_quota_limited", limited)
    results = refresh.refresh_portfolio_prices(frame, today=TODAY)
    assert [call.args[0] for call in fetch.call_args_list] == ["AMD", "NVDA"]
    save.assert_called_once()
    limited.assert_called_once()
    assert results["AMD"].status == "Updated"
    assert results["NVDA"].status == "Provider limit"
    assert results["AAPL"].status == "Not attempted"
    assert "MSFT" not in results


def test_no_quotes_stale_quotes_and_invalid_symbols_do_not_write(monkeypatch):
    fetch = Mock(side_effect=[
        (None, "Invalid symbol"),
        (history(TODAY - timedelta(days=8), 140), None),
        (history(TODAY + timedelta(days=1), 140), None),
    ])
    save = Mock()
    monkeypatch.setattr(refresh, "fetch_alpha_vantage_daily_data", fetch)
    monkeypatch.setattr(refresh, "append_portfolio_prices", save)
    result = refresh.refresh_portfolio_prices(positions("NOPE", "OLD", "FUT", "B@D"), today=TODAY)
    assert [r.status for r in result.values()] == [
        "Ticker not found by provider", "Stale provider quote", "No usable close", "Invalid ticker format",
    ]
    save.assert_not_called()


def test_batch_caps_calls_and_next_batch_prioritizes_untried_symbols(monkeypatch):
    tickers = ["A", "B", "C", "D", "E", "F"]
    fetch = Mock(return_value=(None, "No market data found"))
    monkeypatch.setattr(refresh, "fetch_alpha_vantage_daily_data", fetch)
    prev = refresh.refresh_portfolio_prices(positions(*tickers), today=TODAY)
    assert fetch.call_count == 5
    assert refresh.pending_portfolio_tickers(positions(*tickers), prev)[0] == "F"


def test_database_preserves_existing_dates_and_prices(monkeypatch):
    engine = create_engine("sqlite://")
    database.Base.metadata.create_all(engine)
    monkeypatch.setattr(database, "SessionLocal", sessionmaker(bind=engine))
    seed_date = TODAY - timedelta(days=12)
    refresh.append_portfolio_prices("MSFT", history(seed_date, 100), TODAY)
    responses = pd.concat([history(seed_date, 999), history(TODAY, 120)])
    refresh.append_portfolio_prices("MSFT", responses, TODAY)
    refresh.append_portfolio_prices("MSFT", responses, TODAY)
    with database.get_database_session() as session:
        records = session.query(database.MarketDataCache).order_by(database.MarketDataCache.price_date).all()
        assert [(row.price_date, row.close_price) for row in records] == [
            (seed_date, 100), (TODAY, 120),
        ]
    engine.dispose()


def test_owner_panel_only_refreshes_on_click(monkeypatch):
    monkeypatch.setattr(panel, "is_owner", lambda: True)
    action = Mock(return_value={"AAPL": refresh.PriceRefresh("Updated", "Close saved.")})
    monkeypatch.setattr(panel, "refresh_portfolio_prices", action)
    app = AppTest.from_string("""
import pandas as pd
from ui.portfolio_price_panel import render_portfolio_price_panel
render_portfolio_price_panel(pd.DataFrame({
"Ticker": ["AAPL"], "Price Status": ["Missing"],
"Price Issue": ["No cached quote"], "Price Date": [None]}))
""")
    app.run()
    assert not app.exception
    action.assert_not_called()
    app.button[0].click().run()
    assert not app.exception
    action.assert_called_once()
    monkeypatch.setattr(panel, "is_owner", lambda: False)
    app.run()
    assert not app.button
    action.assert_called_once()


def test_cache_write_failure_is_not_reported_as_updated(monkeypatch):
    monkeypatch.setattr(refresh, "fetch_alpha_vantage_daily_data",
                        Mock(return_value=(history(TODAY, 110), None)))
    save = Mock(side_effect=RuntimeError("sensitive database error"))
    monkeypatch.setattr(refresh, "append_portfolio_prices", save)
    result = refresh.refresh_portfolio_prices(positions("AAPL"), today=TODAY)["AAPL"]
    assert result.status == "Cache write failed"
    assert "sensitive" not in result.detail


def test_refresh_defaults_to_et_today_not_server_utc(monkeypatch):
    # Evening ET is already tomorrow in UTC; the market-date default must
    # come from the ET market clock, not the server clock.
    monkeypatch.setattr(refresh, "et_today", lambda: TODAY)
    monkeypatch.setattr(refresh, "fetch_alpha_vantage_daily_data",
                        Mock(return_value=(history(TODAY, 110), None)))
    monkeypatch.setattr(refresh, "append_portfolio_prices", Mock(return_value=1))
    result = refresh.refresh_portfolio_prices(positions("AAPL"))["AAPL"]
    assert result.status == "Updated"
