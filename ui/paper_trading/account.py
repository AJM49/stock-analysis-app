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

def format_currency(value):
    """Format a number as U.S. currency."""

    try:
        return f"${float(value):,.2f}"
    except (TypeError, ValueError):
        return "$0.00"


def load_position_dashboard(account_id):
    """Build position rows and account market-value totals."""

    positions = get_paper_positions(account_id)
    rows = []

    total_market_value = 0.0
    total_cost_basis = 0.0
    total_unrealized_profit_loss = 0.0
    total_realized_profit_loss = 0.0

    for position in positions:
        quantity = float(position.quantity)
        average_cost = float(position.average_cost)
        current_price = get_current_price(position.ticker)

        if current_price is None:
            current_price = average_cost
            price_status = "Fallback: average cost"
        else:
            current_price = float(current_price)
            price_status = "Current market price"

        cost_basis = quantity * average_cost
        market_value = quantity * current_price
        unrealized_profit_loss = market_value - cost_basis

        if cost_basis == 0:
            unrealized_profit_loss_pct = 0.0
        else:
            unrealized_profit_loss_pct = (
                unrealized_profit_loss / cost_basis
            ) * 100

        realized_profit_loss = float(
            position.realized_profit_loss or 0.0
        )

        total_market_value += market_value
        total_cost_basis += cost_basis
        total_unrealized_profit_loss += unrealized_profit_loss
        total_realized_profit_loss += realized_profit_loss

        rows.append(
            {
                "Ticker": position.ticker,
                "Shares": quantity,
                "Average Cost": average_cost,
                "Current Price": current_price,
                "Cost Basis": cost_basis,
                "Market Value": market_value,
                "Unrealized P/L": unrealized_profit_loss,
                "Unrealized P/L %": unrealized_profit_loss_pct,
                "Realized P/L": realized_profit_loss,
                "Price Source": price_status,
            }
        )

    dataframe = pd.DataFrame(rows)

    totals = {
        "market_value": total_market_value,
        "cost_basis": total_cost_basis,
        "unrealized_profit_loss": total_unrealized_profit_loss,
        "realized_profit_loss": total_realized_profit_loss,
    }

    return dataframe, totals


def render_account_summary(account, totals):
    """Render paper-account summary metrics."""

    cash_balance = float(account.cash_balance)
    market_value = float(totals["market_value"])
    account_equity = cash_balance + market_value
    total_profit_loss = (
        account_equity - float(account.starting_cash)
    )

    if float(account.starting_cash) == 0:
        total_return_pct = 0.0
    else:
        total_return_pct = (
            total_profit_loss / float(account.starting_cash)
        ) * 100

    st.subheader("Account Summary")

    col1, col2, col3, col4 = st.columns(4)

    col1.metric(
        "Cash Balance",
        format_currency(cash_balance),
    )
    col2.metric(
        "Open Positions",
        format_currency(market_value),
    )
    col3.metric(
        "Account Equity",
        format_currency(account_equity),
    )
    col4.metric(
        "Total Return",
        format_currency(total_profit_loss),
        delta=f"{total_return_pct:.2f}%",
    )

    detail_col1, detail_col2, detail_col3 = st.columns(3)

    detail_col1.metric(
        "Starting Cash",
        format_currency(account.starting_cash),
    )
    detail_col2.metric(
        "Unrealized P/L",
        format_currency(totals["unrealized_profit_loss"]),
    )
    detail_col3.metric(
        "Realized P/L",
        format_currency(totals["realized_profit_loss"]),
    )


def render_positions(position_dataframe):
    """Render currently open paper positions."""

    st.subheader("Open Positions")

    if position_dataframe.empty:
        st.info("No open paper positions.")
        return

    from ui.live_quotes import add_live_quote_columns, quotes_allowed

    display_dataframe = add_live_quote_columns(
        position_dataframe, date_column=None
    )
    if quotes_allowed():
        st.caption(
            "Live Price / Day Change % are intraday quotes (display only, "
            "may be delayed); market value still uses the dated close."
        )

    currency_columns = [
        "Average Cost",
        "Current Price",
        "Live Price",
        "Cost Basis",
        "Market Value",
        "Unrealized P/L",
        "Realized P/L",
    ]

    for column in currency_columns:
        if column in display_dataframe.columns:
            display_dataframe[column] = display_dataframe[column].map(
                lambda value: format_currency(value)
                if pd.notna(value) else "N/A"
            )

    if "Day Change %" in display_dataframe.columns:
        display_dataframe["Day Change %"] = display_dataframe[
            "Day Change %"
        ].map(lambda value: f"{float(value):+.2f}%" if pd.notna(value) else "N/A")

    display_dataframe["Unrealized P/L %"] = (
        display_dataframe["Unrealized P/L %"]
        .map(lambda value: f"{float(value):.2f}%")
    )

    st.dataframe(
        display_dataframe,
        use_container_width=True,
        hide_index=True,
    )


def render_account_management(account):
    """Render guarded paper-account reset controls."""

    st.sidebar.header("Paper Account Controls")

    starting_cash = st.sidebar.number_input(
        "Reset Starting Cash",
        min_value=1000.0,
        max_value=10000000.0,
        value=float(account.starting_cash),
        step=1000.0,
        format="%.2f",
        key="paper_reset_starting_cash",
    )

    confirmation = st.sidebar.text_input(
        'Type "RESET" to confirm',
        value="",
        key="paper_reset_confirmation",
    )

    reset_clicked = st.sidebar.button(
        "Reset Paper Account",
        use_container_width=True,
        key="reset_paper_account_button",
    )

    if not reset_clicked:
        return

    if confirmation.strip().upper() != "RESET":
        st.sidebar.error('Type "RESET" before resetting.')
        return

    success, message = reset_paper_account(
        account_id=account.id,
        starting_cash=starting_cash,
    )

    if success:
        st.session_state.pop("last_paper_order", None)
        st.sidebar.success(message)
        st.rerun()

    st.sidebar.error(message)


def render_snapshot_control(account, totals):
    """Save the current paper-account equity state."""

    st.subheader("Performance Snapshot")

    info_column, button_column = st.columns([2, 1])

    info_column.info(
        "Save the current account state to build equity and "
        "drawdown history."
    )

    save_clicked = button_column.button(
        "Save Equity Snapshot",
        type="primary",
        use_container_width=True,
        key="save_paper_equity_snapshot",
    )

    if not save_clicked:
        return

    success, message, _ = save_equity_snapshot(
        account_id=account.id,
        cash_balance=account.cash_balance,
        market_value=totals["market_value"],
        starting_cash=account.starting_cash,
    )

    if success:
        st.success(message)
        st.rerun()

    st.error(message)
