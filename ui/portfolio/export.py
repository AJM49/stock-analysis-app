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

def render_portfolio_export(portfolio_df: pd.DataFrame) -> None:
    """Render portfolio CSV export button."""
    if portfolio_df is None or portfolio_df.empty:
        return

    export_df = portfolio_df.copy()

    csv_data = export_df.to_csv(index=False).encode("utf-8")

    st.download_button(
        label="Download Portfolio Summary CSV",
        data=csv_data,
        file_name="portfolio_summary.csv",
        mime="text/csv",
        use_container_width=True,
    )
