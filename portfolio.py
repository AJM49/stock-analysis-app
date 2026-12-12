from datetime import UTC, datetime
import logging

import pandas as pd
from sqlalchemy.exc import SQLAlchemyError

from core.price_freshness import describe_daily_close, latest_dated_close
from database import get_latest_cached_closes

logger = logging.getLogger(__name__)


def get_cached_portfolio_close(ticker: str):
    """Read a dated close from cache without calling the provider."""
    from services.market_data_service import get_stock_data

    history, _ = get_stock_data(ticker, cache_only=True)
    return latest_dated_close(history)


def get_latest_price_for_ticker(ticker: str) -> float:
    """Return the latest cached close for legacy consumers."""
    price, _, _ = get_cached_portfolio_close(ticker)
    return price or 0.0


def missing_portfolio_prices(portfolio_df: pd.DataFrame) -> pd.Series:
    if portfolio_df is None:
        return pd.Series(dtype=bool)
    if "Price Status" not in portfolio_df:
        return pd.Series(False, index=portfolio_df.index)
    return portfolio_df["Price Status"].eq("Missing")


def empty_portfolio_dataframe():
    return pd.DataFrame(columns=PORTFOLIO_COLUMNS)




def build_portfolio_dataframe(portfolio_positions):
    """Build portfolio analytics dataframe from saved positions."""
    portfolio_rows = []

    if not portfolio_positions:
        return pd.DataFrame(portfolio_rows)

    today = datetime.now(UTC).date()
    cache_unavailable = False
    try:
        closes = get_latest_cached_closes(
            [str(position.ticker) for position in portfolio_positions], through_date=today
        )
    except SQLAlchemyError as error:
        logger.warning("Portfolio closes unavailable: %s", type(error).__name__)
        closes = {}
        cache_unavailable = True

    for position in portfolio_positions:
        ticker = str(position.ticker).strip().upper()
        shares = float(position.shares or 0)
        buy_price = float(position.buy_price or 0)

        cached = closes.get(ticker)
        current_price, price_date, recency = (
            describe_daily_close(*cached, today=today) if cached else (None, None, "Unavailable")
        )
        price_reason = None
        if recency == "Historical close":
            current_price = None
            price_reason = "Stale cached quote"
        elif current_price is None:
            price_reason = "Price cache unavailable" if cache_unavailable else "No cached quote"
        price_status = "Missing" if current_price is None else recency
        cost_basis = shares * buy_price
        current_value = shares * current_price if current_price is not None else None
        gain_loss = current_value - cost_basis if current_value is not None else None
        gain_loss_pct = (
            (gain_loss / cost_basis) * 100
            if gain_loss is not None and cost_basis > 0
            else None
        )

        portfolio_rows.append(
            {
                "Ticker": ticker,
                "Shares": shares,
                "Buy Price": buy_price,
                "Cost Basis": cost_basis,
                "Current Price": current_price,
                "Price Status": price_status,
                "Price Issue": price_reason,
                "Price Date": price_date.isoformat() if price_date is not None else None,
                "Price Source": "Neon cache" if price_date is not None else None,
                "Current Value": current_value,
                "Gain/Loss": gain_loss,
                "Gain/Loss %": gain_loss_pct,
            }
        )

    portfolio_df = pd.DataFrame(portfolio_rows)

    if portfolio_df.empty:
        return portfolio_df

    total_current_value = portfolio_df["Current Value"].sum()

    if missing_portfolio_prices(portfolio_df).any():
        portfolio_df["Allocation %"] = float("nan")
    elif total_current_value > 0:
        portfolio_df["Allocation %"] = (
            portfolio_df["Current Value"] / total_current_value
        ) * 100
    else:
        portfolio_df["Allocation %"] = 0.0

    return portfolio_df


def format_portfolio_dataframe(portfolio_df):
    formatted_df = portfolio_df.copy()

    money_columns = [
        "Buy Price",
        "Current Price",
        "Cost Basis",
        "Current Value",
        "Gain/Loss"
    ]

    for column in money_columns:
        formatted_df[column] = formatted_df[column].map(
            lambda value: f"${value:,.2f}"
        )

    percent_columns = [
        "Gain/Loss %",
        "Allocation %",
        "Volatility %"
    ]

    for column in percent_columns:
        formatted_df[column] = formatted_df[column].map(
            lambda value: f"{value:.2f}%"
        )

    return formatted_df


def calculate_portfolio_risk_score(portfolio_df):
    if portfolio_df.empty:
        return 0, "No portfolio data"

    max_allocation = portfolio_df["Allocation %"].max()
    average_volatility = portfolio_df["Volatility %"].mean()
    position_count = len(portfolio_df)

    score = 0

    if max_allocation >= 50:
        score += 40
    elif max_allocation >= 35:
        score += 25
    elif max_allocation >= 20:
        score += 10

    if average_volatility >= 3:
        score += 40
    elif average_volatility >= 2:
        score += 25
    elif average_volatility >= 1:
        score += 10

    if position_count <= 2:
        score += 20
    elif position_count <= 4:
        score += 10

    if score >= 70:
        label = "High Risk"
    elif score >= 40:
        label = "Moderate Risk"
    else:
        label = "Lower Risk"

    return score, label


def calculate_stop_loss(current_price, stop_loss_pct):
    stop_price = current_price * (1 - stop_loss_pct / 100)
    return stop_price


def calculate_target_price(current_price, target_gain_pct):
    target_price = current_price * (1 + target_gain_pct / 100)
    return target_price


def calculate_risk_reward(current_price, stop_price, target_price):
    downside_risk = current_price - stop_price
    upside_reward = target_price - current_price

    if downside_risk <= 0:
        return 0

    return upside_reward / downside_risk

