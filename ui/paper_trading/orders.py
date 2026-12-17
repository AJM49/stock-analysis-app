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
from services.strategy_paper_bridge import display_rejection_reason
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

from ui.paper_trading.account import format_currency

def render_risk_settings():
    """Render configurable paper-trading risk controls."""

    st.sidebar.divider()
    st.sidebar.header("Paper Trading Risk Controls")

    with st.sidebar.expander("Risk Settings", expanded=False):
        max_order_value_pct = st.number_input(
            "Maximum Order Value %",
            min_value=0.1,
            max_value=100.0,
            value=float(
                DEFAULT_RISK_SETTINGS["max_order_value_pct"]
            ),
            step=0.5,
            format="%.2f",
            key="risk_max_order_value_pct",
        )

        max_position_value_pct = st.number_input(
            "Maximum Position Value %",
            min_value=0.1,
            max_value=100.0,
            value=float(
                DEFAULT_RISK_SETTINGS[
                    "max_position_value_pct"
                ]
            ),
            step=0.5,
            format="%.2f",
            key="risk_max_position_value_pct",
        )

        minimum_cash_reserve_pct = st.number_input(
            "Minimum Cash Reserve %",
            min_value=0.0,
            max_value=100.0,
            value=float(
                DEFAULT_RISK_SETTINGS[
                    "minimum_cash_reserve_pct"
                ]
            ),
            step=0.5,
            format="%.2f",
            key="risk_minimum_cash_reserve_pct",
        )

        max_share_quantity = st.number_input(
            "Maximum Shares Per Order",
            min_value=0.000001,
            max_value=1000000.0,
            value=float(
                DEFAULT_RISK_SETTINGS["max_share_quantity"]
            ),
            step=1.0,
            format="%.6f",
            key="risk_max_share_quantity",
        )

        duplicate_order_window_seconds = st.number_input(
            "Duplicate Protection Window",
            min_value=0,
            max_value=3600,
            value=int(
                DEFAULT_RISK_SETTINGS[
                    "duplicate_order_window_seconds"
                ]
            ),
            step=1,
            key="risk_duplicate_window",
        )

        warn_order_value_pct = st.number_input(
            "Order Warning Threshold %",
            min_value=0.0,
            max_value=100.0,
            value=float(
                DEFAULT_RISK_SETTINGS[
                    "warn_order_value_pct"
                ]
            ),
            step=0.5,
            format="%.2f",
            key="risk_warn_order_value_pct",
        )

        warn_position_value_pct = st.number_input(
            "Position Warning Threshold %",
            min_value=0.0,
            max_value=100.0,
            value=float(
                DEFAULT_RISK_SETTINGS[
                    "warn_position_value_pct"
                ]
            ),
            step=0.5,
            format="%.2f",
            key="risk_warn_position_value_pct",
        )

    return {
        "max_order_value_pct": max_order_value_pct,
        "max_position_value_pct": max_position_value_pct,
        "minimum_cash_reserve_pct": minimum_cash_reserve_pct,
        "max_share_quantity": max_share_quantity,
        "duplicate_order_window_seconds": int(
            duplicate_order_window_seconds
        ),
        "warn_order_value_pct": warn_order_value_pct,
        "warn_position_value_pct": warn_position_value_pct,
    }


def render_risk_result(risk_result):
    """Render a paper-order risk evaluation."""

    level = risk_result.get("level", "PASS")
    message = risk_result.get(
        "message",
        "Risk check completed.",
    )

    if level == "BLOCK":
        st.error(message)
    elif level == "WARNING":
        st.warning(message)
    else:
        st.success(message)

    for violation in risk_result.get("violations", []):
        st.error("BLOCK: " + str(violation))

    for warning in risk_result.get("warnings", []):
        st.warning("WARNING: " + str(warning))

    metrics = risk_result.get("metrics", {})

    if not metrics:
        return

    metric1, metric2, metric3 = st.columns(3)

    metric1.metric(
        "Order Value",
        format_currency(metrics.get("order_value", 0.0)),
        delta=(
            f'{float(metrics.get("order_value_pct", 0.0)):.2f}% '
            "of starting cash"
        ),
    )

    metric2.metric(
        "Projected Position",
        format_currency(
            metrics.get("projected_position_value", 0.0)
        ),
        delta=(
            f'{float(metrics.get("projected_position_pct", 0.0)):.2f}% '
            "of starting cash"
        ),
    )

    metric3.metric(
        "Projected Cash",
        format_currency(metrics.get("projected_cash", 0.0)),
        delta=(
            f'{float(metrics.get("projected_cash_reserve_pct", 0.0)):.2f}% '
            "reserve"
        ),
    )


def render_order_ticket(account, risk_settings):
    """Render and process a simulated market-order form."""

    st.subheader("Market Order Ticket")

    with st.form(
        "paper_market_order_form",
        clear_on_submit=False,
    ):
        ticker_column, side_column = st.columns(2)

        ticker = ticker_column.text_input(
            "Ticker",
            value="AAPL",
            max_chars=15,
        ).upper().strip()

        side = side_column.selectbox(
            "Side",
            options=["BUY", "SELL"],
        )

        quantity_column, price_column = st.columns(2)

        quantity = quantity_column.number_input(
            "Share Quantity",
            min_value=0.000001,
            value=1.0,
            step=1.0,
            format="%.6f",
        )

        detected_price = None

        if ticker:
            detected_price = get_current_price(ticker)

        default_price = (
            float(detected_price)
            if detected_price is not None
            else 0.01
        )

        execution_price = price_column.number_input(
            "Execution Price",
            min_value=0.01,
            value=round(default_price, 2),
            step=0.01,
            format="%.2f",
            help=(
                "Defaults to the latest cached or provider market price. "
                "You may edit it for paper-trading simulations."
            ),
        )

        estimated_value = float(quantity) * float(execution_price)

        st.info(
            f"Estimated order value: "
            f"{format_currency(estimated_value)}"
        )

        submitted = st.form_submit_button(
            "Submit Paper Order",
            type="primary",
            use_container_width=True,
        )

    if submitted:
        result = execute_market_order(
            account_id=account.id,
            ticker=ticker,
            side=side,
            quantity=quantity,
            execution_price=execution_price,
            risk_settings=risk_settings,
        )

        if result["success"]:
            st.success(result["message"])
            st.session_state["last_paper_order"] = result
            st.rerun()
        else:
            st.error(result["message"])


def render_order_history(account_id):
    """Render submitted and rejected paper orders."""

    st.subheader("Order History")

    orders = get_paper_orders(
        account_id=account_id,
        limit=100,
    )

    if not orders:
        st.info("No paper orders have been submitted.")
        return

    rows = []

    for order in orders:
        rows.append(
            {
                "Order ID": order.id,
                "Submitted": order.submitted_at,
                "Ticker": order.ticker,
                "Side": order.side,
                "Type": order.order_type,
                "Quantity": order.quantity,
                "Requested Price": order.requested_price,
                "Executed Price": order.executed_price,
                "Order Value": order.order_value,
                "Status": order.status,
                "Rejection Reason": display_rejection_reason(order),
            }
        )

    dataframe = pd.DataFrame(rows)

    st.dataframe(
        dataframe,
        use_container_width=True,
        hide_index=True,
    )


def render_trade_history(account_id):
    """Render completed paper trades."""

    st.subheader("Trade History")

    trades = get_paper_trades(
        account_id=account_id,
        limit=100,
    )

    if not trades:
        st.info("No completed paper trades.")
        return

    rows = []

    for trade in trades:
        rows.append(
            {
                "Trade ID": trade.id,
                "Order ID": trade.order_id,
                "Executed": trade.executed_at,
                "Ticker": trade.ticker,
                "Side": trade.side,
                "Quantity": trade.quantity,
                "Execution Price": trade.execution_price,
                "Gross Value": trade.gross_value,
                "Realized P/L": trade.realized_profit_loss,
            }
        )

    dataframe = pd.DataFrame(rows)

    st.dataframe(
        dataframe,
        use_container_width=True,
        hide_index=True,
    )
