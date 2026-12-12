"""Integration regression tests for Valuation Research early-stop placement.

PR #31 review gate: the existing valuation view tests cover the unavailable
renderer directly with mocked Streamlit. These tests run the real
``stock_app.py`` page flow through Streamlit's AppTest with the market-data
controller stubbed to force each early stop, and assert that the Valuation
Research panel still renders with N/A metrics while the fundamentals lookup
never runs.

Hermetic: the database engine/session are redirected to a temporary SQLite
file (same pattern as tests/test_company_profile_cache.py) and the only
market-data entry point the page calls is stubbed, so no network or provider
calls occur.
"""

from __future__ import annotations

from pathlib import Path

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from streamlit.testing.v1 import AppTest

import database

REPO_ROOT = Path(__file__).resolve().parent.parent
STOCK_APP_PATH = REPO_ROOT / "stock_app.py"


@pytest.fixture
def isolated_database(monkeypatch, tmp_path):
    """Point database.engine/SessionLocal at a throwaway SQLite file."""
    test_engine = create_engine(
        f"sqlite:///{tmp_path / 'early_stop.db'}",
        connect_args={"check_same_thread": False},
    )
    test_session_local = sessionmaker(
        autocommit=False,
        autoflush=False,
        bind=test_engine,
    )
    monkeypatch.setattr(database, "engine", test_engine)
    monkeypatch.setattr(database, "SessionLocal", test_session_local)
    database.Base.metadata.create_all(bind=test_engine)
    yield test_engine
    test_engine.dispose()


def _run_stock_app_with_stubbed_market_data(scenario: str) -> AppTest:
    """Execute stock_app.py with load_stock_dashboard_data forced to stop early.

    ``stock_app.py`` does ``from controllers.stock_controller import
    load_stock_dashboard_data``, so the stub is installed on the controller
    module *before* the page module is executed via runpy; the from-import
    then picks up the stub. The fundamentals lookup is replaced with a
    tracker that records (and fails on) any call, and the call log is
    exposed through session state for assertion. Both patches are restored
    in a finally block because st.stop() raises through the script.
    """
    script = f"""
import runpy

import pandas as pd
import streamlit as st

import controllers.stock_controller as stock_controller
import ui.valuation_views as valuation_views

lookup_calls = []


def _tracking_lookup(*args, **kwargs):
    lookup_calls.append(args)
    raise AssertionError(
        "calculate_cached_valuation must not run on an early-stop path"
    )


def _stubbed_load(ticker, period, force_refresh=False, cache_only=True):
    scenario = {scenario!r}
    if scenario == "empty_history":
        return stock_controller.StockLoadResult(
            ticker=ticker,
            period=period,
            info={{}},
            history=pd.DataFrame(),
            error_message=None,
            is_quota_error=False,
            price_change=0.0,
            price_change_pct=0.0,
        )
    if scenario == "quota_error":
        return stock_controller.StockLoadResult(
            ticker=ticker,
            period=period,
            info={{}},
            history=pd.DataFrame(),
            error_message="API quota exceeded",
            is_quota_error=True,
            price_change=0.0,
            price_change_pct=0.0,
        )
    return stock_controller.StockLoadResult(
        ticker=ticker,
        period=period,
        info={{}},
        history=pd.DataFrame(),
        error_message="provider unavailable",
        is_quota_error=False,
        price_change=0.0,
        price_change_pct=0.0,
    )


st.session_state["valuation_lookup_calls"] = lookup_calls

_original_load = stock_controller.load_stock_dashboard_data
_original_lookup = valuation_views.calculate_cached_valuation
stock_controller.load_stock_dashboard_data = _stubbed_load
valuation_views.calculate_cached_valuation = _tracking_lookup
try:
    runpy.run_path({str(STOCK_APP_PATH)!r}, run_name="__main__")
finally:
    stock_controller.load_stock_dashboard_data = _original_load
    valuation_views.calculate_cached_valuation = _original_lookup
"""
    return AppTest.from_string(script).run(timeout=60)


@pytest.mark.parametrize(
    "scenario",
    ["empty_history", "market_data_error", "quota_error"],
)
def test_valuation_panel_renders_na_on_early_stop(isolated_database, scenario):
    app = _run_stock_app_with_stubbed_market_data(scenario)

    assert not app.exception, [str(e.value) for e in app.exception]

    subheaders = [element.value for element in app.subheader]
    assert "Valuation Research" in subheaders

    metrics = {element.label: element.value for element in app.metric}
    assert metrics["Calculated trailing P/E"] == "N/A"
    assert metrics["Free cash flow yield"] == "N/A"

    # The early stop must not reach the fundamentals adapter.
    assert app.session_state["valuation_lookup_calls"] == []
