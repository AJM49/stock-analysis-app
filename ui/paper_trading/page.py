"""Streamlit paper-trading dashboard."""

import pandas as pd
import streamlit as st

from ui.owner_access import render_owner_access, require_owner

from database import get_active_paper_account
from database import get_or_create_paper_account
from database import get_paper_orders
from database import get_paper_positions
from database import get_paper_trades
from database import init_database
from database import get_database_session
from market_data import get_current_price
from services.paper_trading_service import execute_market_order
from services.paper_trading_analytics import calculate_paper_trading_analytics
from services.paper_portfolio_exposure import calculate_portfolio_exposure
from services.paper_portfolio_rebalance import calculate_rebalance_plan
from services.paper_rebalance_execution import execute_rebalance_batch
from services.paper_rebalance_execution import validate_rebalance_batch
from services.paper_rebalance_audit import get_rebalance_batch
from services.paper_rebalance_audit import get_rebalance_batches
from services.paper_rebalance_audit import get_rebalance_batch_items
from services.paper_rebalance_audit import json_loads
from services.paper_trading_risk import DEFAULT_RISK_SETTINGS
from services.paper_trading_risk import evaluate_pre_trade_risk
from services.paper_trading_performance import get_paper_equity_snapshots
from services.paper_trading_performance import reset_paper_account
from services.paper_trading_performance import save_equity_snapshot


PAGE_TITLE = "Paper Trading"
DEFAULT_STARTING_CASH = 100000.0

from ui.paper_trading.account import load_position_dashboard, render_account_management, render_account_summary, render_positions, render_snapshot_control
from ui.paper_trading.analytics import render_performance_history, render_portfolio_exposure, render_trading_analytics
from ui.paper_trading.orders import render_order_history, render_order_ticket, render_risk_settings, render_trade_history
from ui.paper_trading.rebalance_execution import render_rebalance_history
from ui.paper_trading.rebalance_planning import render_portfolio_rebalancing
from ui.paper_trading.strategy_bridge import render_strategy_bridge

def render_paper_trading_page():
    """Render the complete paper-trading dashboard."""

    st.title("Paper Trading Dashboard")
    st.caption(
        "Execute simulated market orders without risking real capital."
    )

    account = get_active_paper_account()

    if account is None:
        account = get_or_create_paper_account(
            starting_cash=DEFAULT_STARTING_CASH,
        )

    render_account_management(account)
    risk_settings = render_risk_settings()

    position_dataframe, totals = load_position_dashboard(
        account.id
    )

    render_account_summary(
        account=account,
        totals=totals,
    )

    render_snapshot_control(
        account=account,
        totals=totals,
    )

    render_performance_history(account.id)

    st.divider()

    render_trading_analytics(account.id)

    st.divider()

    render_portfolio_exposure(
        account=account,
        position_dataframe=position_dataframe,
        risk_settings=risk_settings,
    )

    st.divider()

    render_portfolio_rebalancing(
        account=account,
        position_dataframe=position_dataframe,
        risk_settings=risk_settings,
    )

    st.divider()

    render_rebalance_history(
        account_id=account.id,
    )

    st.divider()

    render_strategy_bridge(
        account=account,
        risk_settings=risk_settings,
    )

    st.divider()

    order_column, position_column = st.columns(
        [1, 2],
        gap="large",
    )

    with order_column:
        render_order_ticket(
            account=account,
            risk_settings=risk_settings,
        )

    with position_column:
        render_positions(position_dataframe)

    st.divider()

    history_tab, trades_tab = st.tabs(
        [
            "Order History",
            "Completed Trades",
        ]
    )

    with history_tab:
        render_order_history(account.id)

    with trades_tab:
        render_trade_history(account.id)

    st.caption(
        "Paper-trading prices are simulations based on the latest "
        "available cached or provider market data."
    )
