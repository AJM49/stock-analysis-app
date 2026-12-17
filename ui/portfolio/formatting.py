from __future__ import annotations
from core.app_logging import log_app_error
from database import save_portfolio_scenario, get_portfolio_scenarios, delete_portfolio_scenario, ensure_portfolio_scenario_table, get_portfolio_scenario_database_health, delete_duplicate_portfolio_scenarios, get_app_database_health

import pandas as pd
import streamlit as st

REPORT_SPRINT_VERSION = "Sprint 64"
REPORT_FEATURE_LABEL = "Portfolio Reporting and Decision Support"
import plotly.express as px
from services.portfolio_analytics_service import build_portfolio_risk_flags, build_sector_exposure_dataframe, build_position_weight_dataframe, calculate_portfolio_risk_score
from portfolio import calculate_target_price, missing_portfolio_prices
from portfolio import calculate_stop_loss
from portfolio import calculate_risk_reward

def make_arrow_safe(dataframe: pd.DataFrame) -> pd.DataFrame:
    """Return dataframe copy that is safe for Streamlit Arrow rendering."""
    if dataframe is None:
        return pd.DataFrame()

    safe_df = dataframe.copy()

    for column in safe_df.columns:
        if safe_df[column].dtype == "object":
            safe_df[column] = safe_df[column].astype(str)

    return safe_df


def format_portfolio_dataframe(portfolio_df: pd.DataFrame) -> pd.DataFrame:
    """Format portfolio dataframe for display."""
    if portfolio_df is None or portfolio_df.empty:
        return pd.DataFrame()

    display_df = portfolio_df.copy()

    currency_columns = [
        "Buy Price",
        "Cost Basis",
        "Current Price",
        "Live Price",
        "Current Value",
        "Gain/Loss",
    ]

    percent_columns = [
        "Gain/Loss %",
        "Day Change %",
        "Allocation %",
        "Volatility %",
    ]

    for column in currency_columns:
        if column in display_df.columns:
            display_df[column] = display_df[column].map(
                lambda value: f"${float(value):,.2f}" if pd.notna(value) else "N/A"
            )

    for column in percent_columns:
        if column in display_df.columns:
            display_df[column] = display_df[column].map(
                lambda value: f"{float(value):.2f}%" if pd.notna(value) else "N/A"
            )

    return display_df


def get_position_weight_status(allocation_pct: float) -> tuple[str, str]:
    """Return position weight label and risk note."""
    if allocation_pct >= 50:
        return (
            "Concentrated risk",
            "This position is more than half of the portfolio.",
        )

    if allocation_pct >= 25:
        return (
            "Heavy position",
            "This position has meaningful concentration risk.",
        )

    if allocation_pct >= 10:
        return (
            "Moderate position",
            "This position is within a normal active range.",
        )

    return (
        "Small position",
        "This position has limited portfolio impact.",
    )
