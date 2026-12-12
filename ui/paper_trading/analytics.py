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

from ui.paper_trading.account import format_currency

def render_performance_history(account_id):
    """Render paper-account equity and drawdown history."""

    st.subheader("Paper Trading Performance")

    snapshots = get_paper_equity_snapshots(
        account_id=account_id,
        limit=500,
    )

    if not snapshots:
        st.info(
            "No equity snapshots saved. "
            "Save a snapshot to start performance tracking."
        )
        return

    rows = []

    for snapshot in snapshots:
        rows.append(
            {
                "Snapshot Time": snapshot.snapshot_time,
                "Account Equity": snapshot.account_equity,
                "Peak Equity": snapshot.peak_equity,
                "Return %": snapshot.total_return_pct,
                "Drawdown": snapshot.drawdown_value,
                "Drawdown %": snapshot.drawdown_pct,
                "Cash Balance": snapshot.cash_balance,
                "Market Value": snapshot.market_value,
                "Total P/L": snapshot.total_profit_loss,
            }
        )

    history_dataframe = pd.DataFrame(rows)
    history_dataframe["Snapshot Time"] = pd.to_datetime(
        history_dataframe["Snapshot Time"],
        errors="coerce",
    )
    history_dataframe = history_dataframe.dropna(
        subset=["Snapshot Time"]
    ).sort_values("Snapshot Time")

    if history_dataframe.empty:
        st.info("No valid equity snapshot records were found.")
        return

    latest = history_dataframe.iloc[-1]

    metric1, metric2, metric3, metric4 = st.columns(4)

    metric1.metric(
        "Latest Equity",
        format_currency(latest["Account Equity"]),
    )
    metric2.metric(
        "Peak Equity",
        format_currency(latest["Peak Equity"]),
    )
    metric3.metric(
        "Drawdown",
        format_currency(latest["Drawdown"]),
        delta=f'{float(latest["Drawdown %"]):.2f}%',
    )
    metric4.metric(
        "Return",
        f'{float(latest["Return %"]):.2f}%',
    )

    equity_chart = history_dataframe[
        [
            "Snapshot Time",
            "Account Equity",
            "Peak Equity",
        ]
    ].set_index("Snapshot Time")

    st.line_chart(
        equity_chart,
        use_container_width=True,
    )

    drawdown_chart = history_dataframe[
        [
            "Snapshot Time",
            "Drawdown %",
        ]
    ].set_index("Snapshot Time")

    st.line_chart(
        drawdown_chart,
        use_container_width=True,
    )

    with st.expander(
        "View Equity Snapshot History",
        expanded=False,
    ):
        st.dataframe(
            history_dataframe,
            use_container_width=True,
            hide_index=True,
        )


def format_profit_factor(value):
    """Format a profit-factor value for display."""

    if value is None:
        return "N/A"

    try:
        numeric_value = float(value)
    except (TypeError, ValueError):
        return "N/A"

    if numeric_value == float("inf"):
        return "∞"

    return f"{numeric_value:.2f}"


def render_trading_analytics(account_id):
    """Render closed-trade analytics for a paper account."""

    st.subheader("Closed-Trade Analytics")

    analytics = calculate_paper_trading_analytics(
        account_id=account_id
    )

    closed_trades = int(analytics["closed_trades"])

    if closed_trades == 0:
        st.info(
            "No completed SELL trades are available for "
            "closed-trade analytics."
        )
        return

    metric1, metric2, metric3, metric4 = st.columns(4)

    metric1.metric(
        "Closed Trades",
        closed_trades,
        delta=(
            f'{analytics["winning_trades"]} wins / '
            f'{analytics["losing_trades"]} losses'
        ),
    )

    metric2.metric(
        "Win Rate",
        f'{float(analytics["win_rate_pct"]):.2f}%',
    )

    metric3.metric(
        "Net Realized P/L",
        format_currency(
            analytics["net_realized_profit_loss"]
        ),
    )

    metric4.metric(
        "Trade Expectancy",
        format_currency(
            analytics["trade_expectancy"]
        ),
        help=(
            "Average realized profit or loss per completed "
            "SELL trade."
        ),
    )

    detail1, detail2, detail3, detail4 = st.columns(4)

    detail1.metric(
        "Profit Factor",
        format_profit_factor(
            analytics["profit_factor"]
        ),
        help=(
            "Gross profit divided by absolute gross loss."
        ),
    )

    detail2.metric(
        "Average Gain",
        format_currency(
            analytics["average_gain"]
        ),
    )

    detail3.metric(
        "Average Loss",
        format_currency(
            analytics["average_loss"]
        ),
    )

    detail4.metric(
        "Break-Even Trades",
        int(analytics["breakeven_trades"]),
    )

    result1, result2, result3, result4 = st.columns(4)

    result1.metric(
        "Largest Winner",
        format_currency(
            analytics["largest_winner"]
        ),
    )

    result2.metric(
        "Largest Loser",
        format_currency(
            analytics["largest_loser"]
        ),
    )

    result3.metric(
        "Gross Profit",
        format_currency(
            analytics["gross_profit"]
        ),
    )

    result4.metric(
        "Gross Loss",
        format_currency(
            analytics["gross_loss"]
        ),
    )

    ticker_tab, closed_trade_tab = st.tabs(
        [
            "Performance by Ticker",
            "Closed-Trade History",
        ]
    )

    with ticker_tab:
        ticker_rows = analytics["by_ticker"]

        if not ticker_rows:
            st.info("No ticker-level analytics are available.")
        else:
            ticker_dataframe = pd.DataFrame(ticker_rows)

            ticker_dataframe = ticker_dataframe.rename(
                columns={
                    "ticker": "Ticker",
                    "closed_trades": "Closed Trades",
                    "winning_trades": "Wins",
                    "losing_trades": "Losses",
                    "breakeven_trades": "Break-Even",
                    "win_rate_pct": "Win Rate %",
                    "gross_profit": "Gross Profit",
                    "gross_loss": "Gross Loss",
                    "net_realized_profit_loss": "Net Realized P/L",
                    "trade_expectancy": "Expectancy",
                    "profit_factor": "Profit Factor",
                    "shares_sold": "Shares Sold",
                    "sell_value": "Sell Value",
                }
            )

            currency_columns = [
                "Gross Profit",
                "Gross Loss",
                "Net Realized P/L",
                "Expectancy",
                "Sell Value",
            ]

            for column in currency_columns:
                ticker_dataframe[column] = (
                    ticker_dataframe[column].map(
                        format_currency
                    )
                )

            ticker_dataframe["Win Rate %"] = (
                ticker_dataframe["Win Rate %"].map(
                    lambda value: f"{float(value):.2f}%"
                )
            )

            ticker_dataframe["Profit Factor"] = (
                ticker_dataframe["Profit Factor"].map(
                    format_profit_factor
                )
            )

            st.dataframe(
                ticker_dataframe,
                use_container_width=True,
                hide_index=True,
            )

    with closed_trade_tab:
        closed_trade_rows = analytics[
            "closed_trade_rows"
        ]

        if not closed_trade_rows:
            st.info("No completed SELL trades are available.")
        else:
            closed_trade_dataframe = pd.DataFrame(
                closed_trade_rows
            )

            closed_trade_dataframe = (
                closed_trade_dataframe.rename(
                    columns={
                        "trade_id": "Trade ID",
                        "order_id": "Order ID",
                        "executed_at": "Executed",
                        "ticker": "Ticker",
                        "side": "Side",
                        "quantity": "Quantity",
                        "execution_price": "Execution Price",
                        "gross_value": "Gross Value",
                        "realized_profit_loss": "Realized P/L",
                        "result": "Result",
                    }
                )
            )

            for column in [
                "Execution Price",
                "Gross Value",
                "Realized P/L",
            ]:
                closed_trade_dataframe[column] = (
                    closed_trade_dataframe[column].map(
                        format_currency
                    )
                )

            st.dataframe(
                closed_trade_dataframe,
                use_container_width=True,
                hide_index=True,
            )


def render_portfolio_exposure(
    account,
    position_dataframe,
    risk_settings,
):
    """Render portfolio allocation and concentration analytics."""

    st.subheader("Portfolio Exposure and Risk")

    if position_dataframe.empty:
        position_rows = []
    else:
        position_rows = position_dataframe.to_dict(
            orient="records"
        )

    exposure_settings = {
        "max_position_value_pct": risk_settings.get(
            "max_position_value_pct",
            20.0,
        ),
        "warning_position_value_pct": risk_settings.get(
            "warn_position_value_pct",
            15.0,
        ),
        "minimum_cash_reserve_pct": risk_settings.get(
            "minimum_cash_reserve_pct",
            10.0,
        ),
    }

    exposure = calculate_portfolio_exposure(
        cash_balance=account.cash_balance,
        position_rows=position_rows,
        settings=exposure_settings,
    )

    metric1, metric2, metric3, metric4 = st.columns(4)

    metric1.metric(
        "Cash Allocation",
        f'{float(exposure["cash_allocation_pct"]):.2f}%',
        delta=format_currency(
            exposure["cash_balance"]
        ),
    )

    metric2.metric(
        "Invested Allocation",
        f'{float(exposure["invested_allocation_pct"]):.2f}%',
        delta=format_currency(
            exposure["invested_value"]
        ),
    )

    metric3.metric(
        "Position Count",
        int(exposure["position_count"]),
    )

    largest_ticker = (
        exposure["largest_position_ticker"]
        or "None"
    )

    metric4.metric(
        "Largest Position",
        largest_ticker,
        delta=(
            f'{float(exposure["largest_position_weight_pct"]):.2f}% '
            "of equity"
        ),
    )

    detail1, detail2, detail3, detail4 = st.columns(4)

    detail1.metric(
        "Diversification Score",
        f'{float(exposure["diversification_score"]):.2f}/100',
        help=(
            "Higher scores indicate a more evenly distributed "
            "portfolio. A one-position portfolio scores zero."
        ),
    )

    detail2.metric(
        "Concentration Index",
        f'{float(exposure["concentration_index"]):.4f}',
        help=(
            "Sum of squared invested-position weights. "
            "Lower values generally indicate broader diversification."
        ),
    )

    detail3.metric(
        "Largest Position Limit Used",
        (
            f'{float(exposure["largest_position_limit_utilization_pct"]):.2f}%'
        ),
        delta=(
            f'Limit: '
            f'{float(exposure["max_position_limit_pct"]):.2f}%'
        ),
    )

    detail4.metric(
        "Cash Reserve Coverage",
        f'{float(exposure["cash_reserve_utilization_pct"]):.2f}%',
        delta=(
            f'Minimum reserve: '
            f'{float(exposure["cash_reserve_limit_pct"]):.2f}%'
        ),
        help=(
            "A value of 100% means the portfolio exactly meets "
            "the configured minimum cash reserve."
        ),
    )

    st.caption(
        "Largest-position utilization compares the position's "
        "portfolio weight with the configured maximum-position limit."
    )

    warnings = exposure.get("warnings", [])

    if warnings:
        st.warning(
            "Portfolio risk controls require attention."
        )

        for warning in warnings:
            st.warning(str(warning))
    else:
        st.success(
            "Portfolio exposure is within the configured "
            "concentration and cash-reserve limits."
        )

    position_rows = exposure.get("positions", [])

    if not position_rows:
        st.info(
            "No open positions are available for exposure analysis."
        )
        return

    exposure_dataframe = pd.DataFrame(position_rows)

    exposure_dataframe = exposure_dataframe.rename(
        columns={
            "ticker": "Ticker",
            "quantity": "Shares",
            "average_cost": "Average Cost",
            "current_price": "Current Price",
            "cost_basis": "Cost Basis",
            "market_value": "Market Value",
            "unrealized_profit_loss": "Unrealized P/L",
            "portfolio_weight_pct": "Portfolio Weight %",
            "invested_weight_pct": "Invested Weight %",
            "unrealized_risk_contribution_pct": (
                "Unrealized Risk Contribution %"
            ),
            "position_limit_utilization_pct": (
                "Position Limit Used %"
            ),
            "concentration_status": "Risk Status",
        }
    )

    currency_columns = [
        "Average Cost",
        "Current Price",
        "Cost Basis",
        "Market Value",
        "Unrealized P/L",
    ]

    for column in currency_columns:
        exposure_dataframe[column] = (
            exposure_dataframe[column].map(
                format_currency
            )
        )

    percentage_columns = [
        "Portfolio Weight %",
        "Invested Weight %",
        "Unrealized Risk Contribution %",
        "Position Limit Used %",
    ]

    for column in percentage_columns:
        exposure_dataframe[column] = (
            exposure_dataframe[column].map(
                lambda value: f"{float(value):.2f}%"
            )
        )

    display_columns = [
        "Ticker",
        "Shares",
        "Market Value",
        "Portfolio Weight %",
        "Invested Weight %",
        "Unrealized P/L",
        "Unrealized Risk Contribution %",
        "Position Limit Used %",
        "Risk Status",
    ]

    st.dataframe(
        exposure_dataframe[display_columns],
        use_container_width=True,
        hide_index=True,
    )
