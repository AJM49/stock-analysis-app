from datetime import date, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import pandas as pd
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from streamlit.testing.v1 import AppTest

import controllers.stock_controller as controller
import database
from core import price_freshness
from services import fundamentals_status as status
from valuation.sec_nvda import NVDA_CASH_FLOW, NVDA_DILUTED_EPS


def test_nvda_reviewed_inputs_and_guard_dates():
    on = date(2026, 12, 11)
    assert NVDA_DILUTED_EPS.diluted_eps == 9.31
    assert NVDA_CASH_FLOW.free_cash_flow == 148_723_000_000
    assert NVDA_CASH_FLOW.shares == 24_000_000_000
    for item in [NVDA_DILUTED_EPS, NVDA_CASH_FLOW]:
        assert item.usable_on(on)
        assert not item.usable_on(date(2026, 12, 9))
        assert not item.usable_on(date(2027, 5, 1))


def test_refresh_status_is_per_ticker_and_recovery_replaces_limit(tmp_path, monkeypatch):
    engine = create_engine(f"sqlite:///{tmp_path / 'status.db'}")
    database.Base.metadata.create_all(engine)
    monkeypatch.setattr(status, "get_database_session", sessionmaker(bind=engine))
    first = datetime(2026, 12, 12, 15)
    assert status.save_refresh_outcome("NVDA", "rate-limited", first)
    engine.dispose()  # Read through a fresh database connection.
    assert status.read_refresh_outcome("NVDA") == "rate-limited"
    assert status.read_refresh_outcome("AAPL") is None
    assert status.save_refresh_outcome("NVDA", "saved", first + timedelta(minutes=1))
    assert status.save_refresh_outcome("NVDA", "rate-limited", first)
    assert status.read_refresh_outcome("NVDA") == "saved"
    monkeypatch.setattr(status, "utc_now", lambda: first)
    assert "stale" in status.profile_status(first - timedelta(days=8), None)
    assert "cached" in status.profile_status(first, None)


def test_research_shows_saved_quota_outcome_and_calculates_nvda_after_reload(tmp_path, monkeypatch):
    engine = create_engine(f"sqlite:///{tmp_path / 'app.db'}")
    monkeypatch.setattr(database, "engine", engine)
    monkeypatch.setattr(status, "get_database_session", sessionmaker(bind=engine))
    history = pd.DataFrame({
        "Date": pd.to_datetime(["2026-12-10", "2026-12-11"]),
        "Open": [198, 200], "High": [202, 203], "Low": [195, 196],
        "Close": [199, 200], "Adjusted Close": [199, 200], "Volume": [10, 12],
    })
    latest = price_freshness.latest_dated_close
    monkeypatch.setattr(price_freshness, "latest_dated_close",
                        lambda history: latest(history, today=date(2026, 12, 12)))
    load = Mock(return_value=SimpleNamespace(
        info={}, history=history, error_message=None, is_quota_error=False,
    ))
    monkeypatch.setattr(controller, "load_stock_dashboard_data", load)
    refresh = Mock(return_value="Market data provider limit reached.")
    monkeypatch.setattr(controller, "refresh_company_fundamentals", refresh)
    root = Path(__file__).resolve().parents[1] / "stock_app.py"

    def open_nvda():
        app = AppTest.from_file(root, default_timeout=10).run()
        return app.text_input(key="primary_ticker_input").set_value("NVDA").run()

    app = open_nvda()
    assert not app.exception and not app.error
    assert any("Price current · Company profile not loaded" in c.value for c in app.caption)
    next(c for c in app.checkbox if c.label == "Use cached data only").uncheck().run()
    next(b for b in app.button if b.label == "Refresh NVDA company fundamentals").click().run()
    assert not app.exception and not app.error
    engine.dispose()
    rebooted = open_nvda()
    assert not rebooted.exception and not rebooted.error
    assert any("Price current · Company profile not loaded · Last fundamentals refresh rate-limited" in c.value
               for c in rebooted.caption)
    assert any("1045810" in m.value and "Estimated trailing diluted EPS: $9.31" in m.value
               for m in rebooted.markdown)
    metrics = {m.label: m.value for m in rebooted.metric}
    assert metrics["Calculated trailing P/E"] == "21.48x"
    assert metrics["Free cash flow yield"] == "3.10%"
    refresh.assert_called_once_with("NVDA")
    assert all(call.kwargs == {"cache_only": True} for call in load.call_args_list)
