from datetime import date, datetime
from pathlib import Path
from unittest.mock import Mock

from sqlalchemy import create_engine, event
from sqlalchemy.orm import sessionmaker
from streamlit.testing.v1 import AppTest

import database
import services.market_data_service as market
import ui.portfolio_workspace as portfolio_workspace
import ui.owner_access as owner_access


def test_one_grouped_cache_summary_and_one_batch_close_query(monkeypatch):
    engine = create_engine("sqlite://")
    database.Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine)
    monkeypatch.setattr(database, "SessionLocal", factory)
    with factory() as session:
        session.add_all([
            database.MarketDataCache(ticker=ticker, price_date=when, close_price=close,
                                     fetched_at=datetime(2026, 12, 11))
            for ticker, when, close in [
                ("AAPL", date(2026, 12, 8), 90),
                ("AAPL", date(2026, 12, 9), 95),
                ("AAPL", date(2026, 12, 10), 0),
                ("AAPL", date(2027, 1, 1), 1000),
                ("MSFT", date(2026, 12, 10), 200),
                ("XYZ", date(2026, 12, 9), None),
            ]
        ])
        session.commit()
    selects = []

    @event.listens_for(engine, "before_cursor_execute")
    def record(_, __, sql, *args):
        if sql.lstrip().upper().startswith("SELECT"):
            selects.append(sql)

    result = database.get_latest_cached_closes(
        ["aapl", "AAPL", "MSFT", "XYZ"], through_date=date(2026, 12, 11)
    )
    assert result == {"AAPL": (95, date(2026, 12, 9)), "MSFT": (200, date(2026, 12, 10))}
    assert len(selects) == 1
    summary = database.get_market_data_cache_summary()
    assert len(selects) == 2 and "GROUP BY" in selects[-1].upper()
    assert summary[0] == {
        "ticker": "AAPL", "row_count": 4,
        "oldest_date": date(2026, 12, 8), "newest_date": date(2027, 1, 1),
        "last_fetched": datetime(2026, 12, 11),
    }
    engine.dispose()


def test_research_never_loads_portfolio_history_or_provider_on_first_open(monkeypatch):
    portfolio = Mock()
    prices = Mock(side_effect=AssertionError("unexpected provider price request"))
    profiles = Mock(side_effect=AssertionError("unexpected provider profile request"))
    monkeypatch.setattr(portfolio_workspace, "render_portfolio_workspace", portfolio)
    monkeypatch.setattr(market, "fetch_alpha_vantage_daily_data", prices)
    monkeypatch.setattr(market, "fetch_alpha_vantage_company_overview", profiles)
    app = AppTest.from_file(Path(__file__).resolve().parents[1] / "stock_app.py", default_timeout=10).run()
    assert not app.exception
    assert next(w for w in app.radio if w.label == "Workspace").value == "Research"
    assert any(h.value == "Data Confidence" for h in app.subheader)
    portfolio.assert_not_called()
    prices.assert_not_called()
    profiles.assert_not_called()
    monkeypatch.setattr(owner_access, "require_owner", lambda: None)
    next(w for w in app.radio if w.label == "Workspace").set_value("Portfolio").run()
    portfolio.assert_called_once()


def test_portfolio_reports_load_only_when_selected(monkeypatch):
    import pandas as pd

    history = Mock(return_value=[])
    report = Mock()
    overview = Mock()
    monkeypatch.setattr(portfolio_workspace, "get_portfolio_positions", lambda: [])
    monkeypatch.setattr(portfolio_workspace, "build_portfolio_dashboard_data", lambda _: pd.DataFrame())
    monkeypatch.setattr(portfolio_workspace, "render_portfolio_sidebar", lambda: None)
    monkeypatch.setattr(portfolio_workspace, "render_portfolio_dashboard", overview)
    monkeypatch.setattr(portfolio_workspace, "get_portfolio_snapshots", history)
    monkeypatch.setattr(portfolio_workspace, "render_portfolio_report_summary", report)
    app = AppTest.from_string(
        "from ui.portfolio_workspace import render_portfolio_workspace\nrender_portfolio_workspace()"
    ).run()
    assert not app.exception
    overview.assert_called_once()
    history.assert_not_called()
    report.assert_not_called()
    next(w for w in app.radio if w.label == "Portfolio section").set_value("Reports").run()
    assert not app.exception
    history.assert_called_once_with(limit=100)
    report.assert_called_once()
