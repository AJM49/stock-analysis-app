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

def build_rebalance_batch_dataframe(batches):
    """Convert rebalance audit batches to a display dataframe."""

    rows = []

    for batch in batches:
        rows.append(
            {
                "Batch ID": batch.id,
                "Batch UID": batch.batch_uid,
                "Created": batch.created_at,
                "Started": batch.started_at,
                "Completed": batch.completed_at,
                "Status": batch.status,
                "Selected": batch.selected_count,
                "Filled": batch.filled_count,
                "Failed": batch.failed_count,
                "Not Executed": batch.unexecuted_count,
                "Estimated Buys": (
                    batch.estimated_buy_value
                ),
                "Estimated Sells": (
                    batch.estimated_sell_value
                ),
                "Stop on Failure": (
                    batch.stop_on_failure
                ),
                "Message": batch.result_message,
            }
        )

    return pd.DataFrame(rows)


def build_rebalance_item_dataframe(items):
    """Convert rebalance audit items to a display dataframe."""

    rows = []

    for item in items:
        rows.append(
            {
                "Sequence": item.sequence_number,
                "Ticker": item.ticker,
                "Action": item.action,
                "Requested Quantity": (
                    item.requested_quantity
                ),
                "Requested Price": (
                    item.requested_price
                ),
                "Estimated Value": (
                    item.estimated_value
                ),
                "Status": item.status,
                "Order ID": item.order_id,
                "Trade ID": item.trade_id,
                "Owned Before": (
                    item.owned_quantity_before
                ),
                "Quantity After": (
                    item.quantity_after
                ),
                "Cash After": (
                    item.cash_balance_after
                ),
                "Realized P/L": (
                    item.realized_profit_loss
                ),
                "Executed": item.executed_at,
                "Message": item.result_message,
            }
        )

    return pd.DataFrame(rows)


def build_portfolio_comparison(
    pre_portfolio,
    post_portfolio,
):
    """Compare pre- and post-rebalance position quantities."""

    pre_portfolio = pre_portfolio or {}
    post_portfolio = post_portfolio or {}

    pre_positions = {
        str(row.get("ticker", "")).upper(): row
        for row in pre_portfolio.get("positions", [])
        if row.get("ticker")
    }

    post_positions = {
        str(row.get("ticker", "")).upper(): row
        for row in post_portfolio.get("positions", [])
        if row.get("ticker")
    }

    tickers = sorted(
        set(pre_positions) | set(post_positions)
    )

    rows = []

    for ticker in tickers:
        pre_row = pre_positions.get(ticker, {})
        post_row = post_positions.get(ticker, {})

        quantity_before = float(
            pre_row.get("quantity", 0.0) or 0.0
        )
        quantity_after = float(
            post_row.get("quantity", 0.0) or 0.0
        )

        average_cost_before = float(
            pre_row.get("average_cost", 0.0) or 0.0
        )
        average_cost_after = float(
            post_row.get("average_cost", 0.0) or 0.0
        )

        realized_before = float(
            pre_row.get(
                "realized_profit_loss",
                0.0,
            )
            or 0.0
        )
        realized_after = float(
            post_row.get(
                "realized_profit_loss",
                0.0,
            )
            or 0.0
        )

        rows.append(
            {
                "Ticker": ticker,
                "Quantity Before": quantity_before,
                "Quantity After": quantity_after,
                "Quantity Change": (
                    quantity_after - quantity_before
                ),
                "Average Cost Before": (
                    average_cost_before
                ),
                "Average Cost After": (
                    average_cost_after
                ),
                "Realized P/L Before": (
                    realized_before
                ),
                "Realized P/L After": (
                    realized_after
                ),
                "Realized P/L Change": (
                    realized_after - realized_before
                ),
            }
        )

    return pd.DataFrame(rows)


def render_json_settings_table(title, values):
    """Render a dictionary as a two-column table."""

    st.markdown(f"##### {title}")

    if not isinstance(values, dict) or not values:
        st.info(f"No {title.lower()} were stored.")
        return

    rows = []

    for key, value in sorted(values.items()):
        rows.append(
            {
                "Setting": str(key),
                "Value": value,
            }
        )

    st.dataframe(
        pd.DataFrame(rows),
        use_container_width=True,
        hide_index=True,
    )
